"""Battle executor: presses the buttons for one battle decision, stops at the next one.

The LLM is never in the button loop. `battle_turn` moves the menu cursors by RAM value, answers
nothing it cannot identify, and after the decision presses A only through screens it recognises. In
a Nuzlocke a wrong press (answering a learn-move prompt, cancelling an evolution with B, skipping a
nickname) is permanent, so every loop iteration re-reads the screen first and presses nothing on one it
cannot identify (D-058). `learn_move` lives in `learn.py`, `catch` in `catch.py`, the item action in `use_item.py`; they
share this loop.

Rules this module keeps:
  * B is never pressed except as the explicit evolution `cancel`, the No of a learn prompt, and the own back of a
    recognised battle sub-menu (the open move menu, the battle bag) to the action menu, read back after each B. The
    party menu never gets a B: the voluntary one cannot be told from the forced one after a faint or a prompt.
  * `ended` needs a stable overworld (30 frames, R9) and nothing is pressed after it (D-057).
  * Unknown callback2 -> `interrupted/unknown_screen` with `observed_callback2`, no press.
"""

from __future__ import annotations

import copy
import math
import re
import struct
from dataclasses import dataclass, field, replace

from pipeline.battle.catch import CatchMixin
from pipeline.state.reader import badges_readable, read_badges
from pipeline.battle.condition_rules import choice_lock, move_lock
from pipeline.battle.condition_discovery import (STATUS3_PRIORS, VANILLA_STATUS3_PRIORS, WINDOW_AFTER, WINDOW_BEFORE,
                                                 DiscoveryQueue, gone, wanted)
from pipeline.battle.conditions import MOVE_RE, RESTORE_NOTE, ConditionsTracker, prefix_side, status2_confirmed
from pipeline.battle.doubles import DoublesMixin
from pipeline.battle.field import FieldTracker, normalize, weather_from_ram
from pipeline.battle.hits import (CURE_EFFECTS, FAILED, HURT_RE, LANDED_RE, NO_TARGET, SPEED_ABILITIES, SPLIT, STATUS_ABILITIES,
                                  STATUS_ITEMS, STATUS_PAGE, HitTracker, status_result, wrap_id)
from pipeline.battle.hits_doubles import FieldHitTracker, snap_row
from pipeline.battle.learn import LearnMixin, learn_discovered
from pipeline.battle.orders import LOCKED, _check_slot, fielded, switch_refusal
from pipeline.battle.power_rules import CALLS_A_MOVE
from pipeline.battle.condition_rules import end_of_turn
from pipeline.battle.mechanics import EFFECT_MAP, NO_BADGE_BOOST_BATTLES, _n, rules_for, setup_stages, target_of
from pipeline.battle.preview import (battle_preview, compact_turn, evolution_packet, mechanics_field, move_learn_packet,
                                     switch_held, trainer_items, upper_pct, wild_run)
from pipeline.battle.screen import STABLE_FRAMES, Screen, flat, prompt_kind, read_screen, stable_overworld
from pipeline.battle.seats import POSITIONS, battle_format, seat, you_battlers
from pipeline.state.reader import (ABILITY_SETTING, BATTLE_FLAG, SCREEN_NOTES, battle_flag_on, battle_menu_open, party_menu_kind,
                                   number_team, set_abilities, team_order)
from pipeline.battle.state import NATURES, TURN_COUNTER, read_battle, read_turn_counter
from pipeline.battle.switch import SwitchMixin
from pipeline.battle.texts import FAINTED, FALLBACK, KEYS, LOST, MOVE_REFUSALS, PLAYER_FLED, WON, load_texts
from pipeline.battle.use_item import ItemMixin
from pipeline.battle.watch import WATCH_STEP, FrameClient, watch_ranges
from pipeline.emu.client import BridgeError, BridgeTimeout, KeyPress
from pipeline.nuzlocke.rules import NO_TRAINER_ITEMS
from pipeline.rom.profile import require
from pipeline.rom.tables import type_list, type_name
from pipeline.state.pokemon import PARTY_MON_SIZE, Mon, decode_party_mon

A_HOLD, A_RELEASE = 4, 20
CURSOR_HOLD, CURSOR_RELEASE = 4, 8
CURSOR_WAIT = 24            # frames to let a cursor redraw before it is re-read
MAX_FRAMES = 3000
MAX_CALL_FRAMES = 10 * MAX_FRAMES   # hard cap: text that never stops changing (pages cycling) still ends the call
FORCED_FRAMES = 240         # after A on FIGHT: the move menu, or (Encore) the turn's first text
MENU_LEAVE_POLLS = 6        # after a committing A, how long the old menu may still show
IDLE_STEP = 10
# A page whose printer is idle advances by itself and gets no A, but for the level-up stats box: it waits on the
# joypad, not the printer (2 As, D-057), under the "grew to Lv." line. Its A comes after this many idle frames.
# shortcut: unmeasured; chosen well over the box's slide-in and stat print (a press before its wait state is dropped
# and simply comes again after another bound); read the box's own state if a live check shows a miss.
LEVEL_BOX_FRAMES = 120
# the scene stops only while B is HELD during its sprite cycle (pokeemerald Task_EvolutionScene checks heldKeys ==
# B_BUTTON each frame), never on a tap before it: B is held in steps of this many frames, the screen read between
EVO_HOLD_STEP = 30
UNKNOWN_FRAMES = 120        # an unknown callback2 must persist this long before it is a stop
BACK_FRAMES = 300           # after a sub-menu's B: the bag fades out and the battle screen is redrawn
BACKS = {"move_menu": 1, "bag": 2}   # Bs per sub-menu: the bag's item menu (USE/CANCEL) is a level inside it

# Grid cursor moves on the 2x2 menus: slot = 2 * row + col.
GRID_KEYS = (("Right", lambda s: s + 1, lambda s: s % 2 == 0), ("Left", lambda s: s - 1, lambda s: s % 2 == 1),
             ("Down", lambda s: s + 2, lambda s: s < 2), ("Up", lambda s: s - 2, lambda s: s >= 2))
FORCE_OUT_EFFECTS = frozenset({"EFFECT_ROAR", "EFFECT_HIT_SWITCH_TARGET"})   # in a wild battle they end it (D-178)
# moves whose type is not (only) their ROM row's, or that hit without one: the type chart cannot say how effective
# status moves that change nobody's HP when they are used (mechanics.EFFECT_MAP), but for raises paid in HP or a Berry
NO_HP_KINDS = {"status", "drop", "confuse", "attract", "raise"}
RAISE_COSTS_HP = {"EFFECT_BELLY_DRUM", "EFFECT_FILLET_AWAY", "EFFECT_CLANGOROUS_SOUL", "EFFECT_CURSE", "EFFECT_STUFF_CHEEKS"}
# what the menus print themselves (the action menu's question, the move menu's type box): no battle news, and an A on it
# while the menu opens chooses in the menu
MENU_TEXT = ("what will", "type/")
# what the engine writes into the text buffer to draw elsewhere: a health box's name ("VILEPLUME♀"), the move menu's names
# and PP. Never a sentence; the move menu's names and every name are at most 16 characters.
LABEL_RE = re.compile(r".{0,15}[^.!?…]")
TAKES_PP = {"spite", "eerie spell"}         # moves that lower the PP of their target's last move
NO_CHART = frozenset("EFFECT_" + e for e in (
    "HIDDEN_POWER", "WEATHER_BALL", "NATURAL_GIFT", "CHANGE_TYPE_ON_ITEM", "TERRAIN_PULSE", "REVELATION_DANCE",
    "RAGING_BULL", "IVY_CUDGEL", "AURA_WHEEL", "TERA_BLAST", "TERA_STARSTORM", "TWO_TYPED_MOVE", "SUPER_EFFECTIVE_ON_ARG",
    "STRUGGLE", "RECOIL_HP_25", "BEAT_UP", "FUTURE_SIGHT"))
ANSWERABLE_PROMPTS = ("use_next", "nickname", "shift", "add_to_party")
ADD_TO_PARTY_ANSWERS = {"yes": "the party screen opens to choose the Pokémon that goes to the PC in its place (backing "
                               "out of it sends the new one to the PC)",
                        "no": "the new Pokémon goes to the PC; the party stays as it is"}
SENT_TO_PC_HINT = ("the party screen asks which Pokémon goes to the PC so that the new one joins the party: "
                   "press_buttons Up/Down, `look` after each, then A on it (A sends it at once); B backs out and sends the "
                   "new one to the PC. Then battle_turn({\"advance\": true})")
NO_COUNTER_NOTE = ("this call played more than one of your turns (a locked move: Rollout, Outrage, a recharge...); "
                   "the profile has no battle turn counter, so turns are labelled by counting action menus and the "
                   "whole span's hits carry one turn (run `nuz discover <rom> --only battle_turn`)")
FIELD_SCENE_EXITS = ("party_menu", "bag", "field_bag", "overworld")   # where a field evolution scene hands back


def ball_caught(text: str) -> bool:
    """The ball worked: "Gotcha!\nX was caught!" (not Sticky Web's "X was caught in a Sticky Web!")."""
    return re.search(r"gotcha! .{1,40}? was caught!", flat(text)) is not None


def grid_path(cur: int, target: int, valid: set[int]) -> list[str] | None:
    """Shortest key list moving a 2x2 cursor from `cur` to `target` over existing slots."""
    if cur == target:
        return []
    seen, queue = {cur: []}, [cur]
    for s in queue:
        for key, step, ok in GRID_KEYS:
            n = step(s)
            if ok(s) and n in valid and n not in seen:
                seen[n] = seen[s] + [key]
                if n == target:
                    return seen[n]
                queue.append(n)
    return None


@dataclass
class Call:
    goal: dict
    steps: int = 0
    frames: int = 0
    quiet_frames: int = 0          # frames since the last new text page: the timeout (a locked move's turns run long)
    idle_frames: int = 0           # frames waited on an idle-printer page since the last new page or A (level-up box)
    lines: list = field(default_factory=list)
    events: list = field(default_factory=list)
    expect_leave: bool = False     # a committing A was pressed: the old menu is still showing for a moment
    seen_busy: bool = False
    leave_polls: int = 0
    evo_mode: str | None = None    # "allow": A only on the identified evolution screen
    stale: set = field(default_factory=set)   # prompt texts already answered (the buffer keeps them a while)
    unknown_cb: int | None = None  # current unknown callback2 and the frames it has been seen for
    unknown_frames: int = 0
    transient: list = field(default_factory=list)   # every distinct unknown callback2 seen
    move_slot: int | None = None   # the move whose A was pressed (a dropped press is retried once)
    move_retries: int = 0
    text_after_move: bool = False  # battle text was read (and paged by A where it waited) in this call: never re-press it
    closed_first: str | None = None    # the sub-menu this action closed with B before acting ("bag", "move_menu")
    forced: str | list | None = None   # FIGHT opened no move menu, the game took it (Encore): the move asked (singles)
                                       # or the positions (doubles)
    hits: list = field(default_factory=list)   # a single battle's hit records taken so far (_take_hits)
    before: int = 0                    # len(lines) at the action menu the action was given at
    began_ctr: int | None = None       # turn_ctr as the call began
    turn_ctr: int | None = None        # the game's battle turn counter last read (None: the profile has none)


EVOLVING = KEYS["evolving"][1]
EVO_END = "(?:evolved into|stopped evolving)"


def _said(scr: Screen, key: str, dotted=()) -> frozenset[str]:
    """The flat sentences holding `key` (a regex) in either text buffer; a name in `dotted` keeps its "." (as
    HitTracker.feed: "Mr. Mime" is one name, not two sentences)."""
    out: set[str] = set()
    for buf in (scr.text, scr.vartext):
        t = flat(buf)
        for name in dotted:
            t = t.replace(flat(name), flat(name).replace(".", "\0"))
        out |= {m.strip().replace("\0", ".") for m in re.findall(rf"[^.!?]*{key}[^.!?]*", t)}
    return frozenset(out)


def _turn_text(s: Screen) -> bool:
    """Battle text that is turn news (not the action menu's "What will X do?")."""
    raw = " ".join(s.text.split())
    return s.phase in ("busy", "printing") and bool(raw) and not raw.lower().startswith("what will")


def _forced_note(call: Call, mon) -> dict:
    """{move, asked, note} for a turn whose move the game chose: the move from "<our mon> used X!" in the turn text."""
    names = {n.casefold() for n in (getattr(mon, "nickname", None), getattr(mon, "name", None)) if n}
    used = next((m.group(2) for ln in call.lines if (m := re.match(r"(.+?) used (.+?)!", ln))
                 and m.group(1).strip().casefold() in names), None)
    return {"move": used, "asked": call.forced,
            "note": "FIGHT opened no move menu: the game chose the move itself (Encore, or another lock) and the turn "
                    "played as a normal turn" + ("" if used else "; which move it used was not read (see `hits`)")}


def _no_pp_left(st) -> bool:
    """RAM shows every known move at 0 PP: FIGHT is how the game lets this Pokémon Struggle."""
    moves = st.player.moves if st is not None else []
    return bool(moves) and all(m["pp"] <= 0 for m in moves)


# gStatuses3 facts `trapped` needs: they undo an ability or an Iron Ball, or decide who is on the ground
LIFTS = ("gastro_acid", "embargo", "smack_down", "telekinesis", "magnet_rise")


class BattleActor(LearnMixin, CatchMixin, SwitchMixin, ItemMixin, DoublesMixin):
    run_ledger = None          # () -> the active run's RunLedger or None; the MCP server sets it (catch facts)
    catch_refusal = None       # () -> the rules engine's refusal of a catch now, or None; the MCP server sets it
    run_rules = None           # () -> the active run's Rules or None; the MCP server sets it (trainer_items)
    exp_cap_note = None        # (battler personalities) -> RulesEngine.exp_cap_note or None; the MCP server sets it
    log_battle = None          # () -> the battle open in the run's log (recorder.open_battle_log) or None
    _trainers = None           # extracted/trainers.json rows, loaded on the first trainer preview
    texts = FALLBACK           # the battle text rules (texts.py), the ROM's own once __init__ loads them

    def __init__(self, client, profile, tables, calc=None, reader=None, run_dir=None):
        self.client, self.profile, self.tables, self.calc = client, profile, tables, calc
        if reader is None:
            from pipeline.state.reader import read_state
            reader = read_state
        self._reader = reader
        self.texts = load_texts(getattr(profile, "rom_id", None))
        self.field = FieldTracker(self.texts.phrase_check)
        self.conditions = ConditionsTracker(self.field, ram_confirmed=status2_confirmed(profile),
                                            phrase_check=self.texts.phrase_check)
        self.discovery = DiscoveryQueue(run_dir)              # snapshot pairs for `--only conditions`
        self._snap_before: bytes | None = None
        self._snap_events: list | None = None    # (condition event, its page) told since the last window read; None: no page
        self._playing = False                    # `_play` is observing the pages it watched
        wanted = {"gBattleWeather"} | (set() if gone(profile, "gStatuses3") else {"gStatuses3"})
        self._snap_ok = not wanted <= set(profile.symbols) and "gBattleMons" in profile.symbols
        self.discovery_error: str | None = None
        self._evo: dict | None = None
        self._battle_lines: list[str] = []      # this battle's text across calls (reset where conditions reset)
        move_row = lambda n: (mid := self.tables.move_id(n)) and self.tables.move(mid)   # noqa: E731
        self.hits = HitTracker(self._hit_snap, self._move_effect, self._is_item, move_row, self._matchup,
                               self._party_row)
        self.hits.texts = self.texts
        self.field_hits = FieldHitTracker(self._field_snap, self._move_effect, self._is_item, move_row,
                                          self._matchup, self._party_row)   # double and partner battles
        self.hits.wrap = self.field_hits.wrap = wrap_id(profile)
        self._pending_learn: dict | None = None
        self._learn_ctx: dict | None = None
        self._turn_open = False                  # a move/run/switch/ball was committed and its turn not yet counted
        self._turn_ctr: int | None = None        # the turn counter last synced, across calls (press_buttons turns)
        self._enemy_id: int | None = None        # gEnemyParty[0].personality of the battle the trackers belong to
        self._last_page: str | None = None       # the last battle page observed, across calls
        self._trainer = False                    # a battle screen of this battle read BATTLE_TYPE_TRAINER
        self._turn_restored = False              # the log's turn count was taken (once per actor)
        self._call: Call | None = None           # the call in progress: every turn page it reads is observed
        self._pp_base: dict = {}                 # side -> (personality, {move: PP}, HP) read at the last action menu
        self._pp_rows: dict = {}                 # that menu's snap rows
        self._drowsy: set[str] = set()           # the sides whose battler Yawn had made drowsy there
        self._pp_turn, self._pp_line = 1, 0      # that menu's turn and the length of _battle_lines there
        self._turn_hits: list[dict] = []         # the hit records since that menu, across calls
        self._turn_starts: list[tuple[str, str]] = []    # (condition that began, its page) since that menu
        self._seen = None                        # both battlers as last read since it, kept from the first one at 0 HP
        self._shown: dict | None = None          # the last single preview's foe and own damage rows (_doubt_crits)
        self._items_used: list[dict] = []        # this battle's battle_item events (user, item) from the hit log
        self._item_watch: list[dict] = []        # bag items used this call: their target read page by page (use_item.py)
        self._items_unread = False               # a battle open at a restart: its earlier item lines are not counted
        self._items_ctx: tuple | None = None     # (foe party, player names) read once per battle for trainer_items
        self._run_tries: int | None = 0          # this battle's run actions that reached the escape formula; None: unknown
        self._battle_key: tuple | None = None    # (battle_starts, recoveries) in the run ledger: a rematch keeps the foe ids
        self._own: list = []                     # our party as this call began (a fallen one may be gone at the end)
        self.naming_open = False                 # the last call ended at this battle's naming keyboard (a catch)

    # -- primitives ---------------------------------------------------------------------------
    def _begin(self, goal: dict) -> Call:
        self._check_new_battle()
        self._restore_turn()
        ctr = self._turn_ctr if self._turn_ctr is not None else read_turn_counter(self.client, self.profile)
        self._call = Call(goal=goal, turn_ctr=ctr)
        self._sync_turns(self._call)             # turns played between calls (press_buttons) end here
        self._call.began_ctr = self._call.turn_ctr
        self.naming_open = False
        self._own = self._party()       # refreshes the team order while the party menu is closed (team_order), for a menu later
        self.conditions.ours = {normalize(m.nickname) for m in self._own if m is not None}
        self.hits.alive((m.personality, m.hp) for m in self._own if m is not None)
        return self._call

    def _sync_turns(self, call: Call) -> bool:
        """The game's turn counter (BattleTurnPassed, before the next action selection) is the turn clock when the
        profile has it: one end_turn per turn it moved on, and the committed action is no longer open. True on a move."""
        if call.turn_ctr is None:
            return False
        now = read_turn_counter(self.client, self.profile)
        if now is None or now == call.turn_ctr:
            return False
        for _ in range(now - call.turn_ctr):      # a drop is a new battle's reset: no turn passed
            self.conditions.end_turn()
        call.turn_ctr = self._turn_ctr = now
        self._turn_open = False
        return True

    def _restore_turn(self) -> None:
        """Once per actor (a server start): a battle already open in the run's log is replayed into the conditions
        tracker (its logged text and turn ends: weather, screens, hazards, volatiles, last moves, the turn count). The
        RAM tier still applies on the next state read, over it."""
        if self._turn_restored:
            return
        self._turn_restored = True
        try:
            log = self.log_battle() if self.log_battle else None
        except Exception:  # noqa: BLE001 - an unreadable log leaves the trackers fresh, as before
            log = None
        if not log:
            try:
                scr = self._screen()
                in_battle = scr.mode == "battle"
                # still on its intro: no turn played yet (a grind's battle, whose start the log gets after the call)
                fresh = self.texts.any(("appeared", "trainer_intro", "challenged_by"), flat(scr.text or ""))
            except Exception:  # noqa: BLE001 - unreadable: assume a battle may be open
                in_battle, fresh = True, False
            if in_battle and not fresh:      # an open battle and nothing to replay: a chain under way cannot be counted
                self.conditions.streak = {s: None for s in self.conditions.streak}
                self.conditions.streak_why = {s: "a restart mid-battle with no log to replay"
                                              for s in self.conditions.streak}
                self._items_unread = True
                self._run_tries = None
            return
        if log["steps"]:       # calls before the restart: their run actions are not in the log's text
            self._run_tries = None
        c = self.conditions
        c.reset()
        self.hits.memory.restored = self.field_hits.memory.restored = True   # earlier hits are not replayed
        try:
            self._battle_state()       # the battlers' names first: a line naming neither side ("You used ...") is no one's
        except Exception:  # noqa: BLE001 - unnamed, an unprefixed line reads as ours (Gen 3 prefixes only the foe)
            pass
        for step in log["steps"]:
            # the page still on screen is not fed again by the next call (recorder.open_battle_log's rule)
            self._last_page = None if step["ended"] else (step["lines"][-1] if step["lines"] else self._last_page)
            for line in step["lines"]:
                c.feed(line)
                self._battle_lines.append(line)
                for sent in SPLIT.split(" ".join(line.split())):     # the item lines, as the hit log reads them
                    if (m := MOVE_RE.match(sent)) and self._is_item(m.group(2).strip()):
                        self._items_used.append({"user": m.group(1), "item": m.group(2).strip()})
            if step["ended"]:
                c.end_turn()
        c.turn = log["turn"]           # the log's count (D-159), hit turns included
        if not log["complete"]:
            c.restore_note = RESTORE_NOTE
            self._items_unread = True

    def _tap(self, call: Call, key: str, hold: int = A_HOLD, release: int = A_RELEASE) -> None:
        self._play([KeyPress(keys=(key,), hold=hold, release=release)])
        call.steps += 1
        call.frames += hold + release
        call.quiet_frames += hold + release

    def _wait(self, call: Call, frames: int) -> None:
        self._play([KeyPress(keys=(), hold=0, release=frames)])
        call.frames += frames
        call.quiet_frames += frames

    def _play(self, seq: list[KeyPress]) -> None:
        """Press or wait, observing every text page shown meanwhile with the memory of its own frame: with instant text a
        page is gone in 4 to 20 frames, less than one A with its release."""
        c = self.client
        if not hasattr(c, "watch"):          # a client that only presses
            for s in seq:
                c.press([s]) if s.keys else c.advance(s.release)
            return
        held, live = (c, c.live) if isinstance(c, FrameClient) else (None, c)
        ranges, rom = watch_ranges(self.profile), getattr(self.tables, "rom", None)
        if held is not None:
            held.raws = None                 # a watch that fails leaves the reads after it live
        raws, page = live.watch(seq, ranges, WATCH_STEP), None
        self._playing = True
        try:
            for r in raws:
                if r[0] != page:
                    page = r[0]
                    self.client = FrameClient(live, rom, ranges, r)
                    self._fscreen() if self._doubles() else self._screen()
        finally:
            self.client, self._playing = c, False
        self._pair_window()
        if held is not None:
            held.ranges, held.raws = ranges, raws[-1]

    def _screen(self) -> Screen:
        s = read_screen(self.client, self.profile, self.texts)
        if self._call is not None and s.mode == "battle" and not s.double and _turn_text(s):
            self._observe(self._call, s.text)   # every turn page a call reads, even one it then fails on (D-160)
        return s

    def _double_stop(self, call: Call, scr: Screen) -> dict | None:
        """Stop before any press in a double battle the tools do not play: a wild one."""
        if scr.mode in ("battle", "party_menu") and scr.double and scr.is_trainer is not True:
            return self._res(call, "interrupted", "double_battle_unsupported", self._basic(None, scr),
                             "wild double battles are not supported; nothing was pressed")
        return None

    def _party(self, menu_order: bool = False) -> list[Mon | None]:
        """gPlayerParty in team order: the order every slot number a tool takes or reports means. `menu_order`: as the
        game holds it now, which the open party menu's rows follow (battle order in a battle: for the cursor only)."""
        cnt, party = require(self.profile, "gPlayerPartyCount"), require(self.profile, "gPlayerParty")
        gmain, flag = require(self.profile, "gMain"), self.profile.symbols.get(BATTLE_FLAG)
        reads = [(cnt.addr, 1), (party.addr, 6 * PARTY_MON_SIZE), (gmain.addr, 8)] + ([(flag.addr, 1)] if flag else [])
        abil, btype = (self.profile.symbols.get(k) for k in (ABILITY_SETTING, "gBattleTypeFlags"))
        res = self.client.read_many(reads + ([(abil.addr, 1)] if abil else []) + ([(btype.addr, 4)] if btype else []))
        n, raw = res[0], res[1]
        cb2, bflag = struct.unpack_from("<I", res[2], 4)[0], res[3][0] if flag else None
        # beside a partner empty slots are normal (fewer than three of ours) and the count stops at the first one; the
        # flags outlive the battle
        partner = btype is not None and battle_format(struct.unpack("<I", res[-1])[0]) == "partner" and (
            battle_flag_on(self.profile, bflag) or self.profile.mode_signatures.get("battle") == cb2)
        out = []
        for i in range(6 if partner and n[0] else min(n[0], 6)):
            m = decode_party_mon(raw[i * PARTY_MON_SIZE:(i + 1) * PARTY_MON_SIZE], self.profile.layout)
            if m is None:       # empty, not unread: the game boxed a fallen one at the battle's end, its count still the old one
                if not partner:
                    break
                if menu_order:          # a row the cursor skips (_pm_cursor_to)
                    out.append(None)
                continue
            if isinstance(m, Mon):
                m.slot = i
            out.append(m if isinstance(m, Mon) else None)
        if abil:
            set_abilities(self.profile, res[len(reads)][0], out)
        if menu_order:
            return out
        team = team_order(out, battle_menu_open(self.profile, cb2, bflag), battle_flag_on(self.profile, bflag))
        if team is not None and team is not out:
            number_team(team, partner)
        self._party_order = "team" if team is not None else "menu"   # menu: the team order is unknown (_party_list)
        return out if team is None else team

    def _party_row(self, personality: int) -> dict | None:
        """Our party's Pokemon of `personality` as the hit tracker's snap row (_snap_rows); None when it is not the only
        one (a Ninjask and its Shedinja share it)."""
        found = [m for m in self._party() if m and m.personality == personality]
        if len(found) != 1:
            return None
        m = found[0]
        return {"personality": m.personality, "hp": m.hp, "max_hp": m.max_hp,
                "item": self.tables.item(m.held_item).name if m.held_item else None}

    def _mon_named(self, name: str | None) -> Mon | None:
        if not name:
            return None
        want = name.strip().casefold()
        return next((m for m in self._party() if m and m.nickname.strip().casefold() == want), None)

    def _battle_state(self):
        st = read_battle(self.client, self.profile, self.tables, was_in_battle=True)
        if st is not None:
            self.conditions.observe_state(st)
        st = self._tracked(st)
        if st is not None:
            self._ram_traps(st)
        return st

    def _ram_traps(self, st) -> None:
        """The traps that stop RUN and live outside status2 (expansion 1.9.3 include/constants/battle.h:
        gStatuses3 ROOTED 1 << 10, SKY_DROPPED 1 << 31; gFieldStatuses FAIRY_LOCK 1 << 11), read when the profile
        has the symbol (memory over text), with what lifts, grounds or suppresses a battler (LIFTS). Neither memory nor text (a restart lost the battle's lines): None, unknown.
        1.15.2 has no gStatuses3: the BattlePokemon read already gave ingrain and sky_dropped (state.VOLATILES_FIELDS).
        Doubles (a FieldState): every battler; the text names no position there, so what memory does not hold is unknown,
        but only while a battler on the field knows the move."""
        # shortcut: an Ingrain passed on by Baton Pass to a Pokemon that does not know it reads as no trap when
        # gStatuses3 is not discovered; read the party's moves here if a log shows one
        four = getattr(st, "battlers", None)
        priors = VANILLA_STATUS3_PRIORS if getattr(self.profile, "layout", None) == "vanilla" else STATUS3_PRIORS

        def word(sym, b=0):
            try:
                return struct.unpack("<I", self.client.read(self.profile.symbols[sym].addr + 4 * b, 4))[0]
            except Exception:  # noqa: BLE001 - no symbol or unread memory: the text tier, or unknown
                return None

        def known(effect, mons):
            return any(self.tables.move(m["id"]).effect_name == effect for mon in mons if mon for m in mon.moves)
        for b, mon in enumerate(four or [st.player, getattr(st, "foe", None)]):
            if mon is None:
                continue
            w = word("gStatuses3", b)
            if w is not None:
                mon.volatile.update({k: bool(w & priors[k]) for k in LIFTS if k in priors})
            for k, bit, effect in (("ingrain", 1 << 10, "EFFECT_INGRAIN"), ("sky_dropped", 1 << 31, "EFFECT_SKY_DROP")):
                if w is not None:
                    mon.volatile[k] = bool(w & bit)
                elif k in getattr(mon, "volatile", {}):
                    pass            # the BattlePokemon read gave it (1.15.2 Volatiles): never unknown over RAM
                elif known(effect, [mon] if k == "ingrain" else four) if four else \
                        b == 0 and self._items_unread and k not in self.conditions.vol["you"]:
                    mon.volatile[k] = None
        if (w := word("gFieldStatuses")) is not None:
            st.field["fairy_lock"] = bool(w & 1 << 11)
        elif self._items_unread and "fairy_lock" not in self.conditions.fld and (
                not four or known("EFFECT_FAIRY_LOCK", four)):
            st.field["fairy_lock"] = None
        if s := self.profile.symbols.get("gBattleTypeFlags"):   # BATTLE_TYPE_FIRST_BATTLE 1 << 4: no running at all
            try:
                st.field["first_battle"] = bool(struct.unpack("<I", self.client.read(s.addr, 4))[0] & 1 << 4)
            except Exception:  # noqa: BLE001 - unread: the bit is not claimed
                pass

    def _tracked(self, st):
        """A fresh read (single BattleState or doubles FieldState) with the text trackers' field and conditions:
        every battle format reads them through here."""
        if st is not None:
            try:
                w, self.field.ram_error = weather_from_ram(self.client, self.profile), None
            except Exception as e:  # noqa: BLE001 - the text tracker stays the fallback; the field says why
                w, self.field.ram_error = None, f"gBattleWeather: {type(e).__name__}: {e}"
            self.field.ram_read = False      # this read's: ram_weather sets it when it takes the read's weather
            if w is not None:
                self.field.ram_weather(w, verified="weather_bits" in self.profile.mechanics)
            st.field = self.field.export()
            for b, m in enumerate(getattr(st, "battlers", None) or []):   # doubles: a name on both seats of a side
                if b < 2 and not st.empty(b) and not st.empty(b ^ 2):
                    n, a = (getattr(x, "nickname", None) or x.name for x in (m, st.battlers[b ^ 2]))
                    if n == a:
                        self.conditions.twins.add(("foe" if b & 1 else "you", normalize(n)))
            st.conditions = self.conditions.export()
            st.conditions.hits = (self.field_hits if hasattr(st, "battlers") else self.hits).memory.export()
        return st

    def _move_effect(self, name: str) -> str | None:
        """The ROM's EFFECT_* name of a move the battle text names (a self-fainting move for the hit trackers)."""
        mid = self.tables.move_id(name)
        return getattr(self.tables.move(mid), "effect_name", None) if mid else None

    def _matchup(self, name: str, species_id: int) -> float | None:
        """Move `name`'s type multiplier on the species' own types (ROM type chart); None: the chart cannot tell."""
        # shortcut: a type changed in battle (Soak, Protean, Pixilate, Terastal) is not seen; read gBattleMons' types and
        # the user's ability here if a log shows one wrong
        mv = self.tables.move(self.tables.move_id(name))
        if mv.effect_name in NO_CHART:
            return None
        row, x = self.tables.type_chart().get(type_name(self.tables, mv.type), {}), 1.0
        for t in dict.fromkeys(type_list(self.tables, self.tables.species(species_id).types)):
            x *= row.get(t, 1.0)
        return x if x == 1 or mv.power > 1 else None     # power 1: fixed or computed damage, the page may never come

    def _is_item(self, name: str) -> bool:
        """A name the battle text "used" is an item, not a move (ROM tables); False when the tables cannot say."""
        try:
            return self.tables.move_id(name) is None and self.tables.item_id(name) is not None
        except Exception:  # noqa: BLE001 - no items table: a failed lookup must not lose the turn's events
            return False

    def _hit_snap(self) -> dict | None:
        """{"you": ..., "foe": ...} for the hit tracker; None when the battle cannot be read (never raises)."""
        try:
            st = read_battle(self.client, self.profile, self.tables, was_in_battle=True)
        except Exception:  # noqa: BLE001 - hit records degrade to nulls + unknown
            return None
        if st is None:
            return None
        if self._seen is None or self._seen.player.hp and self._seen.foe.hp:
            self._seen = st
        return self._snap_rows(st)

    @staticmethod
    def _snap_rows(st) -> dict:
        return {k: {"personality": m.personality, "species": m.name, "species_id": m.species_id, "nickname": m.nickname, "level": m.level,
                    "hp": m.hp, "max_hp": m.max_hp, "status": m.status.get("name"), "stages": dict(m.boosts),
                    "item": m.item, "ability": m.ability or None,
                    **({"sleep": n} if (n := m.status.get("sleep_turns")) else {})}     # status_result: a new sleep
                for k, m in (("you", st.player), ("foe", st.foe))}

    def _field_snap(self) -> dict | None:
        """{pos: snap row + battler + seat, or None when empty} for the field hit tracker; None when unreadable."""
        try:
            fs = self._field()
        except Exception:  # noqa: BLE001 - hit records degrade to nulls + unknown
            return None
        if fs is None:
            return None
        return {POSITIONS[b]: snap_row(m, b, seat(b, fs.format)) if m is not None else None
                for b, m in enumerate(fs.battlers)}

    def _doubles(self) -> bool:
        return self._format in ("double", "partner")

    # -- results ------------------------------------------------------------------------------
    def _res(self, call: Call, status: str, reason: str, summary: dict, hint: str | None = None, **extra) -> dict:
        self._call = None
        played = status != "failed" or reason == "bridge_error" or call.text_after_move   # text paged: the turn's own hits
        dbl = self._doubles()
        if dbl:
            if reason in ("turn", "choose_switch"):         # every faint page of the turn has passed
                call.events += self.field_hits.unread_faints(self._field_snap())
            hits = self.field_hits.take_hits() if played else []
        else:                              # not played: they ride on the next call
            hits = self._take_hits(call, reason in ("choose_switch", "choice_prompt")) if played else []
        snap = self._hit_snap() if played and reason != "bridge_error" and not dbl else None
        out = {"status": status, "goal": call.goal, "reason": reason, "steps": call.steps,
               "state_summary": summary, "new_events": list(call.events) + ([{"type": "hits", "hits": hits}] if hits else [])}
        if hint:
            out["hint"] = hint
        if unread := [self._unread_line(h) for h in hits
                      if h["missed"] is None or h.get("move_source") and (not h["text"] or "result" in h)]:
            out["unread"] = unread
        if call.lines and hint != self._log(call):
            out["lines"] = list(call.lines)          # the pages read, when the hint is not them: the log keeps them
        if snap and (snap.get("you") or {}).get("personality") is not None:
            out["active"] = snap["you"]["personality"]   # who is out now (cast: first battle)
        if dbl and played and reason != "bridge_error":
            # gBattleMons directly: read_field reads nothing while the party menu is open
            actives = {POSITIONS[b]: p for b in you_battlers(self._format) if (p := self._active_personality(b))}
            if actives:
                out["actives"] = actives
            if "left" in actives:
                out["active"] = actives["left"]
        if call.closed_first:
            out["closed_first"] = f"the {'battle bag' if call.closed_first == 'bag' else 'move menu'} was open: B closed it first"
        if call.move_retries:
            out["retried"] = True                    # a dropped move press was pressed once more
        if call.transient:
            out["transient_callback2"] = list(call.transient)
        no_counter = call.turn_ctr is None and TURN_COUNTER not in (getattr(self.profile, "symbols", None) or {})
        if no_counter and not dbl and self._our_moves(call.lines) > 1:     # two of our moves: 2 turns
            out["turns_note"] = NO_COUNTER_NOTE
        out.update(extra)
        return out

    def _foe_named(self, m: re.Match) -> bool:
        """A text rule's first placeholder (a name with its prefix, as the ROM renders it) names a foe."""
        return prefix_side(m.group(1), self.conditions.ours, {self.conditions.names["foe"]}) in ("foe", "unknown")

    def _our_moves(self, lines: list[str]) -> int:
        """Our "X used <move>!" lines, the move a calling move (Metronome, Sleep Talk...) uses right after it not
        counted again (the ROM's move effect)."""
        n, caller = 0, False
        for ln in lines:
            m = MOVE_RE.match(ln)
            ours = m is not None and not self._foe_named(m) and not self._is_item(m.group(2).strip())
            if ours and not caller:
                n += 1
            caller = ours and not caller and self._move_effect(m.group(2).strip()) in CALLS_A_MOVE
        return n

    def _log(self, call: Call, prefix: str = "") -> str | None:
        body = "\n".join(call.lines)
        text = (prefix + ("\n" if prefix and body else "") + body).strip()
        return text or None

    @staticmethod
    def _mon_summary(m) -> dict:
        return {"name": m.name, "nick": m.nickname, "level": m.level, "hp": m.hp, "max_hp": m.max_hp,
                "status": m.status.get("name"),
                "moves": [{"slot": i, "name": mv["name"], "pp": mv["pp"]} for i, mv in enumerate(m.moves)]}

    def _basic(self, st, scr: Screen) -> dict:
        # the battle text buffer outlives its battle: on the field it is an older battle's
        out = {"mode": scr.mode, "phase": scr.phase, "text": "" if scr.mode == "overworld" else scr.text.strip()}
        if st is not None:
            out.update(player=self._mon_summary(st.player), foe=self._mon_summary(st.foe),
                       field={k: st.field.get(k) for k in ("weather", "terrain", "trick_room", "side", "source",
                                                           "counters")})
            if any((over := st.field.get("screens_may_be_over") or {}).values()):
                out["field"]["screens_may_be_over"] = over
            if st.conditions is not None:
                out["conditions"] = st.conditions.compact()
        return out

    def _party_facts(self, bm):
        """(battler, EVs): a Mint's nature and friendship from the party mon matched by personality, and its EVs;
        (bm, None) when no party mon matches."""
        me = self._mon_by_pers(bm.personality)      # EVs, a Mint's nature, friendship live only in the party struct
        if me is None:
            return bm, None
        return replace(bm, nature=NATURES[me.nature], friendship=me.friendship), me.evs

    def _boost_badges(self) -> list | None:
        """The badges owned, for the Gen 3 badge boosts: [] in a battle the game gives none (Frontier, link, secret
        base); None when unread."""
        try:
            s = self.profile.symbols.get("gBattleTypeFlags")
            if s and struct.unpack("<I", self.client.read(s.addr, 4))[0] & NO_BADGE_BOOST_BATTLES:
                return []
            return read_badges(self.client, self.profile)
        except Exception:  # noqa: BLE001 - an unreadable flag read: the boost stays a bound
            return None

    def _preview_of(self, st) -> dict:
        player, evs = self._party_facts(st.player)
        st = replace(st, player=player)
        if rules_for(self.profile).get("badge_boost"):
            st = replace(st, badges=self._boost_badges())
        try:
            ledger = self.run_ledger() if self.run_ledger else None
        except Exception:  # noqa: BLE001 - an unreadable run log: the catch rows note what is unknown
            ledger = None
        if ledger is not None and not badges_readable(self.profile):
            ledger = copy.copy(ledger)      # the ledger counts from 0; with the badge flags unread the count is unread
            ledger.badges = None
        out = dict(battle_preview(st, self.tables, self.calc, player_evs=evs,
                                  bench=self._bench((st.player.personality, st.player.species_id)),
                                  balls=self._balls(st), ledger=ledger, run_tries=self._run_tries))
        if "catch" in out and self.catch_refusal:
            try:
                why = self.catch_refusal()
            except Exception:  # noqa: BLE001 - an unreadable run log: odds as before; catch still checks the throw
                why = None
            # rule_check_failed here only means no verdict is logged yet (the preview logs none): catch judges it then
            if why and not why.startswith("rule_check_failed"):
                out["catch"] = {"refused": why}
                out.pop("catch_assumes", None)
        if cap := self._exp_cap_note([st.player.personality]):
            out["exp_over_cap"] = cap
            if isinstance(out.get("catch"), list):
                out["catch_level_cap"] = cap
        if st.is_trainer and (items := self._trainer_items()):
            out["trainer_items"] = items
        self._shown = {"turn": self.conditions.turn, "you": (st.player.nickname or st.player.name, st.player.max_hp),
                       "foe": (st.foe.nickname or st.foe.name, st.foe.max_hp), **{k: out.get(k) or [] for k in (
                           "mine", "theirs", "switch_ins")}}
        return out

    def _trainer_items(self, two: bool = False) -> dict | None:
        """preview.trainer_items for this battle: a use counts when its line names someone other than the player
        ("You" or the player's name); with the player's name unread such a line's owner is unknown (used_unknown).
        A run whose trainers use none (rules battle.trainer_items) says so.
        The foe party and the player's name are read once per battle. `two`: two opponents."""
        try:
            rules = self.run_rules() if self.run_rules else None
            if rules is not None and not rules.trainer_items:
                return {"items": [], "note": NO_TRAINER_ITEMS}
            if self._trainers is None:
                import json

                from pipeline import paths
                self._trainers = json.loads(
                    (paths.rom_dir(self.profile.rom_id) / "extracted" / "trainers.json").read_text())
            if self._items_ctx is None:
                gs = self._reader(self.client, self.profile)
                party = getattr(gs, "enemy_party", None)
                me = frozenset({"you", str(getattr(gs, "player_name", "") or "").strip().casefold()} - {""})
                if not party:
                    return trainer_items(party, self._trainers, [], two=two)     # unread: said, not cached
                self._items_ctx = (party, me)
            party, me = self._items_ctx
            other = [e["item"] for e in self._items_used if str(e.get("user") or "").strip().casefold() not in me]
            named = len(me) > 1
            return trainer_items(party, self._trainers, other if named else [],
                                 used_unknown=self._items_unread or bool(other and not named), two=two)
        except Exception as e:  # noqa: BLE001 - no trainer data or a failed read: said, the preview works without it
            return {"unknown": f"the trainer's items could not be read ({type(e).__name__})"}

    def _run_played(self, call: Call) -> bool:
        """A RUN that did not get away was tried and took the turn, not refused at the menu (one line, no turn): the
        foe's own line follows. That line can be shown too briefly to read: then the game's own words for a failed try
        (1.15.2; older engines print one text for both), or PP or HP that changed, say it."""
        return len(call.lines) > 1 or self.texts.any(("run_failed",), flat(" ".join(call.lines))) \
            or self._changed_since_menu()

    def _run_try(self, call: Call, out: dict) -> None:
        """After a RUN that did not end the battle: a played turn (_run_played) adds one try (TryRunFromBattle's
        runTries, on the formula branch only); a RUN the game refuses (IsRunningFromBattleImpossible) adds none.
        No page read, or a call that did not end on a turn: the count is unknown (with the u8 wrap a missed try can show a
        chance far above the true one)."""
        if self._run_tries is None or out.get("reason") in (
                "battle_won", "battle_lost", "ran", "caught", "foe_fled", "outcome_unknown"):
            return            # unknown stays so; _ended reset the battle: nothing left to count
        # a failed try then the foe's turn may stop at a faint (choose_switch, a use_next prompt): still one try
        if out.get("status") not in ("done", "interrupted") or not call.lines or (
                out.get("reason") != "turn" and len(call.lines) < 2):
            self._run_tries = None
        elif self._run_played(call):
            self._run_tries += 1

    def _exp_cap_note(self, battlers: list) -> dict | None:
        """The rules engine's note when a KO (or a catch: exp as a KO) could take a member past the level cap."""
        try:
            return self.exp_cap_note(battlers) if self.exp_cap_note else None
        except Exception:  # noqa: BLE001 - an unreadable run log or state: no note, catching is never blocked by it
            return None

    def _compact_turn(self, out: dict) -> dict:
        """compact_turn, keeping the full switch_ins rows as `turn_switch_ins` (compact list, full list): the recorder
        logs every foe move's prediction from them, the result carries the compact rows. The exp notes stay out: the
        rules engine's `warnings` of the same result say them, and battle_preview has them."""
        out.pop("exp_over_cap", None)
        out.pop("catch_level_cap", None)
        full = out.get("switch_ins")
        out = compact_turn(out)
        self.turn_switch_ins = (out.get("switch_ins"), full)
        return out

    def _turn_summary(self, st, scr: Screen) -> dict:
        if st is not None and self.calc is not None:
            try:
                out = self._preview_of(st)
                out["phase"] = scr.phase
                return self._compact_turn(out)
            except Exception as e:  # noqa: BLE001 - a calc failure must not hide the decision point
                out = self._basic(st, scr)
                out["preview_error"] = f"{type(e).__name__}: {e}"
                return out
        return self._basic(st, scr)

    def _balls(self, st) -> list:
        """[(ball name, count)] in the bag for a wild battle's catch chances; [] for trainers, an undiscovered
        bag or any read failure (the preview works without it)."""
        if getattr(st, "is_trainer", None) is not False:
            return []
        try:
            return [(self.tables.item(i).name, n) for i, n in self._ball_slots() if n > 0]
        except Exception:  # noqa: BLE001 - bag layout not discovered yet, or a read failed
            return []

    def _bench(self, active: tuple | None = None) -> list:
        """[(slot, Mon)] of the living party members not on the field (switch-in damage); no Eggs, none dead by the
        rules. `active` is the field Pokemon's (personality, species) (after a switch it can be any slot); unread,
        slot 0 is taken as the active one."""
        try:
            party = self._party()
            dead = self._dead(party)
            out = self._fielded(party, [active]) if active is not None and active[0] is not None else {0}
            return [(i, m) for i, m in enumerate(party)
                    if m is not None and m.hp > 0 and not m.is_egg and i not in dead and i not in out]
        except Exception:  # noqa: BLE001 - the preview works without the bench
            return []

    _fielded = staticmethod(fielded)

    def _window(self) -> bytes | None:
        """EWRAM around gBattleMons, for the discovery queue (None once a read has failed)."""
        if not self._snap_ok:
            return None
        try:
            bm = require(self.profile, "gBattleMons")
            return self.client.read(bm.addr - WINDOW_BEFORE, WINDOW_BEFORE + WINDOW_AFTER)
        except Exception as e:  # noqa: BLE001 - discovery is opportunistic, never a reason to fail a turn
            self._snap_ok, self.discovery_error = False, f"{type(e).__name__}: {e}"
            return None

    # -- cursor moves -------------------------------------------------------------------------
    def _read_cursor(self, which: str) -> int:
        s = self._screen()
        return s.action_cursor if which == "action" else s.move_cursor

    def _grid_to(self, call: Call, which: str, target: int, valid: set[int]) -> str | None:
        """Move a 2x2 cursor to `target`, re-reading after every press. None = ok, else a reason."""
        cur = self._read_cursor(which)
        path = grid_path(cur, target, valid)
        if path is None:
            return "menu_desync"
        for key in path:
            self._tap(call, key, CURSOR_HOLD, CURSOR_RELEASE)
            expect = next(step(cur) for k, step, _ in GRID_KEYS if k == key)
            self._wait(call, CURSOR_WAIT)
            cur = self._read_cursor(which)
            if cur != expect:
                return "menu_desync"
        return None if cur == target else "menu_desync"

    def _await(self, call: Call, pred, max_frames: int = 120) -> Screen | None:
        waited = 0
        while True:
            s = self._screen()
            if pred(s):
                return s
            if waited >= max_frames:
                return None
            self._wait(call, IDLE_STEP)
            waited += IDLE_STEP

    # -- the decision -------------------------------------------------------------------------
    def battle_turn(self, action: dict) -> dict:
        """{"run": true} while the intro text still pages ("Wild X appeared!"): page it as {"advance": true} does (A
        on text, nothing else), then run. A stop on the way (a prompt, evolution...) is returned as it is."""
        paged = None
        if action == {"run": True} and (scr := self._screen()).mode == "battle" and not scr.double \
                and scr.phase in ("busy", "printing"):
            paged = self._advance(self._begin({"type": "battle_turn", "advance": True}), scr)
            if (paged["status"], paged["reason"]) != ("done", "turn"):
                return paged
        out = self._battle_turn(action)
        if paged:
            out = {**out, "intro": paged.get("hint"), "new_events": paged["new_events"] + out["new_events"]}
        return out

    def _battle_turn(self, action: dict) -> dict:
        call = self._begin({"type": "battle_turn", **action})
        if "evolution" in action:
            return self._evolution_decision(call, action)
        scr = self._screen()
        if action == {"advance": True} and scr.mode is None:   # back from the party menu (a SHIFT by hand): the battle screen is redrawn under a callback2 no signature names; wait before the singles/doubles dispatch
            call.transient.append(scr.cb2)
            scr = self._await(call, lambda s: s.mode is not None, BACK_FRAMES) or self._screen()
        if stop := self._double_stop(call, scr):
            return stop
        if scr.double and scr.mode in ("battle", "party_menu"):
            return self._doubles_turn(call, action, scr)
        advance = action.get("advance") is True and len(action) == 1
        if not (advance and scr.mode == "bag"):     # an advance pages text: a bag open before it is not its to close
            call.closed_first = self._sub_menu(scr)
            scr = self._to_action_menu(call, scr)
        if scr is None:
            return self._back_failed(call)
        if advance:
            return self._advance(call, scr)
        if list(action) == ["move"] and scr.mode == "battle" and scr.phase in ("busy", "printing"):
            st = self._battle_state()
            if st is not None and any((st.player.volatile or {}).get(k) for k in LOCKED):   # no action menu comes
                slot, names = action["move"], [m["name"] for m in st.player.moves]
                lock = move_lock(st.player, st.conditions) or {}
                forced = lock.get("forced")
                if not forced and not lock.get("skips_turn") and not (st.player.volatile or {}).get("recharge"):
                    last = _n(self.conditions.last_move.get("you") or "")   # Rollout & co: no tracked lock (408)
                    forced = next((n for n in names if _n(n) == last), None)
                if not (isinstance(slot, int) and not isinstance(slot, bool) and 0 <= slot < len(names)) or (
                        forced and names[slot] != forced):
                    return self._res(call, "failed", "illegal_action", self._basic(st, scr),
                                     f"{st.player.nickname or st.player.name} is locked"
                                     + (f" into {forced}" if forced else "") + ": pass its slot or "
                                     "{'advance': true}; nothing was pressed")
                return self._advance(call, scr)
        if self._asks_sent_to_pc(scr):
            return self._res(call, "failed", "not_my_turn", self._basic(None, scr), SENT_TO_PC_HINT + "; nothing was pressed")
        if scr.mode == "party_menu" and list(action) == ["switch"]:
            return self._switch_at_menu(call, action["switch"], scr)
        if scr.mode != "battle" or scr.phase != "action_menu":
            hint = f"battle_turn needs the action menu (screen: {scr.mode}/{scr.phase})"
            if scr.mode == "battle" and scr.phase in ("busy", "printing"):
                hint += "; call battle_turn({'advance': true}) first"
            if scr.mode == "party_menu":
                hint += "; the party menu is open: battle_turn({'switch': n}) picks a slot"
            return self._no_menu(call, scr, hint)
        st = self._battle_state()
        self._pp_mark(st)
        bad = self._check_action(action, st, scr)
        if bad:
            return self._res(call, "failed", bad[0], self._basic(st, scr), bad[1])
        if "switch" in action:
            miss = self._switch_missing()
            if miss:
                return self._res(call, "failed", "not_discovered", self._basic(st, scr),
                                 f"switching needs {', '.join(miss)} in the profile: run `nuz discover <rom> "
                                 "--only field_menus`; nothing was pressed")
            return self._switch_from_action_menu(call, action["switch"], st, scr)
        if "item" in action:
            return self._use_item(call, action, st, scr)
        self._observe(call, scr.text)
        call.before = len(call.lines)
        struggle = "move" in action and _no_pp_left(st)
        if struggle:               # FIGHT with no PP left: the game picks Struggle itself, no move menu opens
            err = self._grid_to(call, "action", 0, {0, 1, 2, 3})
            if err is None:
                self._tap(call, "A")
                call.expect_leave = True
        elif "move" in action:
            err = self._press_move(call, action["move"], st)
        else:
            err = self._grid_to(call, "action", 3, {0, 1, 2, 3})
            if err is None:
                self._tap(call, "A")
                call.expect_leave = True
        if err:
            return self._res(call, "failed", err[0] if isinstance(err, tuple) else err,
                             self._basic(st, self._screen()), err[1] if isinstance(err, tuple) else
                             "cursor did not match after a press; nothing further was pressed")
        self._turn_open = True
        out = self._drive(call)
        if "run" in action and out.get("reason") != "turn":     # _turn_done counts the others, before its preview
            self._run_try(call, out)
        if call.forced:
            out["forced"] = _forced_note(call, st.player)
        return {**out, "struggle": True} if struggle else out

    # -- read-only views (MCP: battle_preview, get_state) ---------------------------------------
    def preview(self) -> dict:
        """The damage preview for the current battle state; {"error": ...} outside battle. Presses nothing."""
        try:
            scr = self._screen()
            if scr.mode == "party_menu":
                return {"error": "the party menu is open, no preview there: in a battle pick with "
                                 "battle_turn({'switch': n}) first"}
            if scr.mode != "battle":
                return {"error": f"not in a battle (screen: {scr.mode})"}
            if self.calc is None:
                return {"error": "the damage calc is not available (is node installed?)"}
            self._check_new_battle()
            self._restore_turn()
            if scr.double:
                fs = self._field()
                if fs is None:
                    return {"error": "no battle state readable"}
                return self._doubles_preview_of(fs, self._fscreen())
            st = self._battle_state()
            if st is None:
                return {"error": "no battle state readable"}
            out = self._preview_of(st)
            out["phase"] = scr.phase
            return out
        except Exception as e:  # noqa: BLE001 - a tool answer, not a crash
            return {"error": f"{type(e).__name__}: {e}"}

    def battle_block(self) -> dict | None:
        """Compact {phase, you, foe, prompt_kind?} for get_state; None when not in a battle."""
        scr = self._screen()
        if scr.mode != "battle":
            return None
        if scr.double:
            return self._doubles_block(scr)
        out: dict = {"phase": scr.phase}
        try:
            st = read_battle(self.client, self.profile, self.tables, was_in_battle=True)
        except Exception:  # noqa: BLE001
            st = None
        if st is not None:
            for k, m in (("you", st.player), ("foe", st.foe)):
                out[k] = {"name": m.name, "hp": f"{m.hp}/{m.max_hp}", "status": m.status.get("name")}
        if scr.phase == "prompt":
            out["prompt_kind"] = prompt_kind(scr.text, self.texts, scr.script_kind)
            out["prompt_basis"] = scr.prompt_basis
        return out

    def answer_prompt(self, answer: str, reason: str = "") -> dict:
        """Yes (A) or No (B) at a battle yes/no prompt that has no dedicated tool. Presses nothing when
        the screen is not such a prompt; then runs the same loop as battle_turn."""
        call = self._begin({"type": "answer_prompt", "answer": answer, "reason": reason})
        scr = self._screen()
        if stop := self._double_stop(call, scr):
            return stop
        if answer not in ("yes", "no"):
            return self._res(call, "failed", "bad_action", self._basic(None, scr), "answer must be 'yes' or 'no'")
        if scr.mode != "battle" or scr.phase != "prompt":
            return self._res(call, "failed", "not_my_turn", self._basic(None, scr),
                             f"no battle prompt is open (screen: {scr.mode}/{scr.phase}); nothing was pressed")
        kind = prompt_kind(scr.text, self.texts, scr.script_kind)
        if kind in ("learn_move", "stop_learning"):
            return self._res(call, "failed", "wrong_tool", self._basic(None, scr),
                             ("this is 'Stop learning X?': learn_move(None, reason) stops learning"
                              if kind == "stop_learning" else
                              "this is a learn-move prompt: use learn_move(forget, reason)") + "; nothing was pressed",
                             prompt_kind=kind, prompt_basis=scr.prompt_basis)
        if kind not in ANSWERABLE_PROMPTS:
            return self._res(call, "failed", "unknown_prompt", self._basic(None, scr),
                             "unrecognised prompt; answer_prompt only handles use_next, nickname, shift and add_to_party; "
                             "nothing was pressed", prompt_kind=kind, prompt_basis=scr.prompt_basis,
                             text=scr.text.strip())
        if answer == "yes" and scr.cursor not in (None, 0):
            # A answers where the cursor is; B is always No. Moving the cursor is not a step this tool knows
            return self._res(call, "failed", "cursor_on_no", self._basic(None, scr),
                             "the yes/no cursor reads NO (from the battle script), so A would answer No; this tool "
                             "does not move the cursor and nothing was pressed", prompt_kind=kind,
                             prompt_basis=scr.prompt_basis)
        raw = " ".join(scr.text.split())
        call.stale.add(raw)
        call.events.append({"type": "prompt_answer", "prompt_kind": kind, "answer": answer, "reason": reason})
        self._tap(call, "A" if answer == "yes" else "B")
        call.expect_leave = False
        return self._drive(call)

    def after_naming(self) -> dict:
        """nickname closed this battle's keyboard (a catch): the battle goes on to its end, and a Pokémon that levelled
        up evolves after it. Drives like battle_turn: interrupted/evolution with the packet (then battle_turn's
        {"evolution": ...} and learn_move answer it) or the battle's end (done/caught). Presses nothing on an unknown
        screen."""
        return self._drive(self._begin({"type": "after_naming"}))

    def _no_menu(self, call: Call, scr: Screen, hint: str) -> dict:
        """failed/not_my_turn with `hint`; on the field with a dialogue open (a trainer's words before the battle), that
        dialogue instead."""
        summary = self._basic(None, scr)
        if scr.mode == "overworld":
            try:
                s = self._reader(self.client, self.profile)
            except Exception:  # noqa: BLE001 - unread: the plain hint
                s = None
            if getattr(s, "mode", None) == "dialogue":
                summary.update(mode="dialogue", text=(s.text or "").strip())
                hint = "no battle has started: a dialogue is open; advance_dialog continues it; nothing was pressed"
        return self._res(call, "failed", "not_my_turn", summary, hint)

    def _advance(self, call: Call, scr: Screen) -> dict:
        """A through battle text (intro, "appeared!") up to the next decision; never B."""
        if scr.mode == "bag":               # no text paged yet: nothing is pressed on a bag
            hint = ("the battle bag is open; a move, item or run action closes it with B; advance does not"
                    if self._battle_bag() else None)
            return self._res(call, "interrupted", "unknown_screen", self._basic(None, scr), hint,
                             observed_callback2=scr.cb2, screen=scr.mode, text=scr.all_text.strip())
        if scr.mode != "battle" or scr.phase not in ("action_menu", "busy", "printing", "prompt"):
            return self._no_menu(call, scr, f"advance needs battle text or the action menu (screen: {scr.mode}/{scr.phase})")
        if scr.phase == "action_menu":
            self._observe(call, scr.text)
            return self._turn_done(call, scr)
        return self._drive(call)

    def _check_action(self, action: dict, st, scr: Screen):
        keys = [k for k in ("move", "switch", "run", "item") if k in action]
        if len(keys) != 1 or len(action) != 1 + (keys == ["item"] and "target" in action):
            return "bad_action", "action must be exactly one of {'move': 0-3}, {'switch': 0-5}, {'run': true}, " \
                                 "{'item': name, 'target': 0-5}, {'evolution': 'allow'|'cancel'}"
        if st is None:
            return "not_my_turn", "no battle state readable"
        if self.run_ledger and ("move" in action or "item" in action):
            # check_orders' rule for singles: matched by personality and species (Ninjask/Shedinja share a personality), as the active one's slot is not read here
            party = self._party()
            dead = self._dead(party)
            if any(i in dead and m.personality == st.player.personality and m.species == st.player.species_id
                   for i, m in enumerate(party) if m):
                return "rule_blocked", (f"{st.player.nickname or st.player.name} is dead by the rules: its only "
                                        "order is a switch; nothing was pressed")
        if "move" in action:
            slot = action["move"]
            if not isinstance(slot, int) or isinstance(slot, bool) or not 0 <= slot <= 3:
                return "illegal_action", f"move slot {slot!r} is not 0-3"
            if slot >= len(st.player.moves):
                return "illegal_action", f"move slot {slot} is empty"
            if st.player.moves[slot]["pp"] <= 0 and not _no_pp_left(st):
                return "illegal_action", f"{st.player.moves[slot]['name']} has 0 PP"
        elif "switch" in action:
            if bad := self._check_switch(action["switch"], (st.player.personality, st.player.species_id)):
                return bad
            try:
                why = switch_held(st, rules_for(getattr(self.tables, "profile", None))).get("switch_blocked")
            except Exception:  # noqa: BLE001 - traps unread: the game judges the switch (`_trapped` closes its refusal)
                why = None
            if why:
                return "illegal_action", f"the switch is blocked: {why}; nothing was pressed"
        elif "item" in action:
            return None                 # the item's own checks (_check_item) read the bag: they run in _use_item
        else:
            if not action["run"]:
                return "bad_action", "'run' must be true"
            if scr.is_trainer:      # unknown is allowed: in a trainer battle the game refuses RUN with harmless text
                return "illegal_action", "no running from a trainer battle"
            try:
                why = scr.is_trainer is False and wild_run(st, rules_for(getattr(self.tables, "profile", None)),
                                                           self._run_tries).get("blocked")
            except Exception:  # noqa: BLE001 - odds unread: the game judges the RUN (a refusal there is harmless text)
                why = None
            if why:
                return "illegal_action", f"RUN is blocked: {why}; nothing was pressed"
        return None

    def _check_switch(self, slot, active: tuple | int | None):
        """(reason, hint) when party slot `slot` cannot be switched to: out of range, empty, fainted or on the field.
        The slot is team order (`_party`). On the field is by `active`, the field Pokemon's (personality, species) or
        its personality alone (orders.switch_refusal): after a switch the active one can be any slot."""
        if not isinstance(slot, int) or isinstance(slot, bool) or not 0 <= slot <= 5:
            return "illegal_action", f"party slot {slot!r} is not 0-5"
        active = active if isinstance(active, tuple) else (active, None)
        if slot == 0 and active[0] is None:
            return "illegal_action", "the active Pokémon cannot be read: slot 0 may be the one on the field"
        party = self._party()
        if why := _check_slot(slot, party, self._dead(party), set(), ""):   # one dead by the rules: rule_blocked
            return why if isinstance(why, tuple) else ("illegal_action", why.lstrip())
        if active[0] is not None and (why := switch_refusal(party, slot, [active])):
            return "illegal_action", why
        return None

    def _party_list(self) -> list[dict]:
        """The party in team order (`_party`), whatever order the open menu shows: the slots `switch` takes. When the
        team order is unknown each row says `order: menu` (the slot is the menu's; the MCP refuses a number then)."""
        out = []
        party = self._party()
        menu = {"order": "menu"} if getattr(self, "_party_order", "team") == "menu" else {}
        partner = self._partner_slots()
        for i, m in enumerate(party):
            if m is None:
                continue
            try:
                sp = self.tables.species(m.species).name
            except Exception:  # noqa: BLE001
                sp = None
            out.append({"slot": i, "nickname": m.nickname, "species": sp, "hp": f"{m.hp}/{m.max_hp}", **menu,
                        **({"partner": True} if i in partner else {})})
        return out

    def _switch_at_menu(self, call: Call, slot, scr: Screen) -> dict:
        """The party menu is open (after "Use next POKéMON?", a forced switch, or a stop earlier): pick `slot`."""
        miss = self._switch_missing()
        if miss:
            return self._res(call, "failed", "not_discovered", self._basic(None, scr),
                             f"switching needs {', '.join(miss)} in the profile; nothing was pressed")
        bad = self._check_switch(slot, self._active_personality())
        if bad:
            return self._res(call, "failed", bad[0], self._basic(None, scr), bad[1] + "; party now: see `party`",
                             party=self._party_list())
        target = self._party()[slot]
        err = self._switch_in(call, target.personality)
        return err if err is not None else self._with_switched_in(self._drive(call), target)

    @staticmethod
    def _with_switched_in(out: dict, mon) -> dict:
        if out.get("status") != "failed":
            out["switched_in"] = ({"nickname": mon.nickname, "personality": mon.personality} if mon is not None
                                  else {"nickname": None, "personality": None, "unknown": ["switched_in"]})
        return out

    def _switch_from_action_menu(self, call: Call, slot: int, st, scr: Screen) -> dict:
        """Voluntary switch: POKéMON on the action menu, then the same pick as at a forced one."""
        pers = self._party()[slot].personality
        self._observe(call, scr.text)
        err = self._grid_to(call, "action", 2, {0, 1, 2, 3})
        if err is None:
            self._tap(call, "A")
            if self._await(call, lambda s: s.mode == "party_menu", 240) is None:
                err = ("menu_desync", "the party menu did not open after A on POKéMON; nothing further was pressed")
        if err:
            return self._res(call, "failed", err[0] if isinstance(err, tuple) else err, self._basic(st, self._screen()),
                             err[1] if isinstance(err, tuple) else "cursor did not match after a press; nothing further was pressed")
        err = self._switch_in(call, pers)
        return err if err is not None else self._with_switched_in(self._drive(call), self._mon_by_pers(pers))

    def _mon_by_pers(self, pers: int):
        return next((m for m in self._party() if m is not None and m.personality == pers), None)

    def _press_move(self, call: Call, slot: int, st):
        err = self._grid_to(call, "action", 0, {0, 1, 2, 3})
        if err:
            return err
        self._tap(call, "A")
        s = self._await(call, lambda s: s.mode == "battle" and (s.phase == "move_menu" or _turn_text(s)),
                        FORCED_FRAMES)
        if s is None and not self._turn_told(call):
            now = self._screen()
            return "menu_desync", (f"A on FIGHT was pressed; the move menu did not open and no battle text ran within "
                                   f"{FORCED_FRAMES} frames (screen: {now.mode}/{now.phase}); nothing further was "
                                   "pressed. If the game runs a turn (a forced move), battle_turn({'advance': true}) "
                                   "plays it")
        if s is None or s.phase != "move_menu":
            # 1.9.3 HandleTurnActionSelectionState: under Encore FIGHT is the whole order, no move menu; the turn runs
            call.expect_leave, call.forced = True, st.player.moves[slot]["name"]
            return None
        err = self._grid_to(call, "move", slot, set(range(len(st.player.moves))))
        if err:
            return err
        self._tap(call, "A")
        call.expect_leave = True
        call.move_slot = slot
        return None

    def _sub_menu(self, scr: Screen) -> str | None:
        """The battle sub-menu on screen whose B is the game's own back toward the action menu, else None (a prompt,
        text, the party menu, an evolution or an unknown screen: B there answers or does something else)."""
        if scr.double:
            return None                 # nothing is pressed in a double battle
        if scr.mode == "battle" and scr.phase == "move_menu":
            return "move_menu"
        return "bag" if scr.mode == "bag" and self._battle_bag() else None

    def _battle_bag(self) -> bool:
        """The open bag is the battle's: not the field bag nor the Mart's SELL bag (by gBagPosition's callback), and
        gBattleMons holds both battlers (expansion clears them when a battle ends)."""
        p = self.profile
        bp, bm = p.symbols.get("gBagPosition"), p.symbols.get("gBattleMons")
        if bp is None or bm is None:
            return False
        stride, sp = int(p.layouts["BattlePokemon.stride"]), int(p.layouts["BattlePokemon"]["species"])
        cb, mons = self.client.read_many([(bp.addr, 4), (bm.addr, 2 * stride)])
        not_battle = {(p.layouts.get("FieldMenus") or {}).get("field_bag_callback"),
                      (p.layouts.get("Mart") or {}).get("sell_bag_callback")}
        return struct.unpack("<I", cb)[0] not in not_battle and all(
            struct.unpack_from("<H", mons, i * stride + sp)[0] for i in (0, 1))

    def _to_action_menu(self, call: Call, scr: Screen) -> Screen | None:
        """Every battle action starts at the action menu: from a recognised sub-menu (`_sub_menu`) press its B, one per
        level, reading the screen after each. Returns the action menu, or `scr` untouched when it is no sub-menu; None
        when a B led anywhere but the action menu or a further level of the same menu (nothing more is pressed)."""
        kind, presses = self._sub_menu(scr), 0
        while kind is not None:
            if presses == BACKS[kind]:
                return None
            self._tap(call, "B")
            presses += 1
            scr = self._await(call, lambda s: s.mode == "battle" and s.phase == "action_menu", BACK_FRAMES)
            if scr is not None:
                return scr
            if self._sub_menu(self._screen()) != kind:
                return None
        return scr

    def _back_failed(self, call: Call) -> dict:
        now = self._screen()
        return self._res(call, "failed", "menu_desync", self._basic(None, now),
                         f"B did not bring back the action menu (screen: {now.mode}/{now.phase}); nothing further was pressed")

    def _move_not_taken(self, call: Call, scr: Screen, why: str) -> dict | None:
        """Still (or back) at the move menu after A on a move. A refusal text is reported and never retried; a drop
        (nothing changed, no text) gets ONE more A, only with the cursor still on the move and no battle text paged since
        the press (text means the turn played and a later A reopened the menu); then it stops."""
        text, ran = flat(scr.all_text), call.move_slot is not None and self._changed_since_menu()
        said = " ".join(scr.all_text.split()) if self.texts.any(MOVE_REFUSALS, text) else None
        if said is None and not self._turn_told(call):      # a refusal that passed inside the A
            said = next((ln for ln in call.lines[call.before:] if self._select_refused(ln)), None)
        if not ran and said:
            return self._res(call, "failed", "move_refused", self._basic(None, scr),
                             f"the game refused the move: {said!r}; nothing was retried")
        # PP, HP or a battler that changed (RAM) says so too: with instant text no "used" page may be read
        played = ran or call.text_after_move and (call.move_slot is None or any(" used " in flat(ln) for ln in call.lines))
        if played:            # the turn played and a stray A on the next FIGHT opened this menu: its B is the back
            back, menu = self._to_action_menu(call, scr), " ".join(scr.text.split())
            while menu and call.lines and call.lines[-1] == menu:
                call.lines.pop()        # the menu's own text ("TYPE/ROCK"), read as a page while it opened or closed
            if menu and self._battle_lines and self._battle_lines[-1] == menu:
                self._battle_lines.pop()
            if back is not None:
                return self._turn_done(call, back)
            call.text_after_move = True
            self._take_hits(call, True)
            why = "the turn played (read `hits`), then the move menu was open and B did not bring back the action menu; " \
                  "nothing further was pressed"
        if played or call.move_slot is None or call.move_retries >= 1 or call.text_after_move \
                or scr.move_cursor != call.move_slot:
            return self._res(call, "failed", "menu_desync", self._basic(self._battle_state(), self._screen()), why)
        call.move_retries += 1
        call.seen_busy, call.leave_polls = False, 0
        self._tap(call, "A")
        return None

    def _turn_told(self, call: Call) -> bool:
        """The turn ran, whatever screen is open by now: a page read since the action was given that is no refusal of it,
        or the game's turn counter moved in this call."""
        self._sync_turns(call)
        return call.turn_ctr != call.began_ctr or any(not self._select_refused(ln) for ln in call.lines[call.before:])

    def _changed_since_menu(self) -> bool:
        """The turn ran: a battler's PP went down, or its HP or the battler itself changed, since the action menu."""
        try:
            st = read_battle(self.client, self.profile, self.tables, was_in_battle=True) if self._pp_base else None
        except Exception:  # noqa: BLE001 - no RAM, no evidence
            st = None
        return st is not None and any(
            b[0] != m.personality or b[2] != m.hp or any(mv["pp"] < b[1].get(mv["name"], 0) for mv in m.moves)
            for b, m in ((self._pp_base["you"], st.player), (self._pp_base["foe"], st.foe)))

    # -- the loop -----------------------------------------------------------------------------
    def _drive(self, call: Call) -> dict:
        live = self.client
        if hasattr(live, "watch"):      # the loop decides on the last frame it watched: a read of its own would cost
            # frames in which a page can come and go
            self.client = FrameClient(live, getattr(self.tables, "rom", None))
        try:
            return self._drive_loop(call)
        except (BridgeError, BridgeTimeout, OSError) as e:    # keep the KO / level-up events gathered so far
            return self._res(call, "failed", "bridge_error", {"error": str(e)}, f"{type(e).__name__}: {e}")
        finally:
            self.client = live

    def _drive_loop(self, call: Call) -> dict:
        """Press A through recognised battle text until the next decision. Never presses on an
        unknown screen, never presses after the overworld is stable."""
        while True:
            if call.quiet_frames >= MAX_FRAMES:      # `lines` carries the pages read
                return self._res(call, "failed", "timeout", {"frames": call.frames, "quiet_frames": call.quiet_frames},
                                 f"no new battle text for {call.quiet_frames} frames; stopped, nothing more pressed")
            if call.frames >= MAX_CALL_FRAMES:
                why = f"the battle text kept changing for {call.frames} frames without reaching a decision; stopped"
                return self._res(call, "failed", "timeout", {"frames": call.frames}, why)
            scr = self._screen()
            if self._evo is not None and self._evo.get("field") and scr.mode in FIELD_SCENE_EXITS:
                return self._field_scene_end(call, scr)
            if scr.mode == "overworld":
                call.frames += STABLE_FRAMES
                call.quiet_frames += STABLE_FRAMES
                if stable_overworld(self.client, require(self.profile, "gMain").addr + 4, scr.cb2):
                    return self._ended(call)
                self._wait(call, 5)
                continue
            r = self._on_battle(call, scr) if scr.mode == "battle" else self._on_other(call, scr)
            if r is not None:
                return r

    def _on_battle(self, call: Call, scr: Screen) -> dict | None:
        if stop := self._double_stop(call, scr):
            return stop
        self._trainer = self._trainer or scr.is_trainer is True
        if not scr.double:      # doubles observe through _fscreen, whose reads only move forward (382/387)
            self._observe(call, scr.text)
        if "is evolving" in flat(scr.text) and call.evo_mode != "allow":
            return self._evolution_stop(call, scr)
        if scr.double:
            return self._on_double(call, scr)
        ph = scr.phase
        if ph in ("action_menu", "move_menu"):
            if call.expect_leave and not call.seen_busy and (self._turn_told(call) or (
                    ph == "action_menu" and call.move_slot is not None and self._changed_since_menu())):
                call.seen_busy = call.text_after_move = True     # it passed inside one press or wait: this menu is the next
            if call.expect_leave and not call.seen_busy:
                call.leave_polls += 1
                if call.leave_polls > MENU_LEAVE_POLLS:
                    why = "the menu did not change after the committing A; nothing further was pressed"
                    return self._move_not_taken(call, scr, why) if ph == "move_menu" else self._res(
                        call, "failed", "menu_desync", self._basic(None, scr), why)
                self._wait(call, 20)
                return None
            if ph == "move_menu":
                return self._move_not_taken(call, scr, "back at the move menu after battle text (the turn may have "
                                                       "played: check `hits`) or after one retry; nothing further "
                                                       "was pressed")
            return self._turn_done(call, scr)
        raw = " ".join(scr.text.split())
        if ph == "prompt":
            if raw in call.stale:
                self._wait(call, IDLE_STEP)         # the buffer still holds the question just answered
                return None
            return self._prompt_stop(call, scr)
        call.seen_busy = True
        # "What will X do?" is printed one controller function before the action menu takes input
        # (HandleChooseActionAfterDma3): an A there lands on FIGHT and opens the move menu
        if not raw or raw.lower().startswith(MENU_TEXT):
            self._wait(call, IDLE_STEP)
            return None
        call.text_after_move = True
        # an A only on a page the printer holds for it (unread printer: every page, as before): an A on a page that
        # prints or advances by itself can land on the next menu (the action menu, then the bag after a ball). Of idle
        # pages only the level-up box and the Pokédex page take an A; any other one that never moves ends in the quiet-frames timeout
        if scr.printer == "printing" or scr.phase == "printing":    # the phase: a question the script calls no box yet
            self._wait(call, IDLE_STEP)
            return None
        # (the Pokédex page, live task 24: callback2 stays the battle's, the text stays "X's data was added to the
        # POKéDEX.", one A closes it)
        if scr.printer == "idle" and (call.idle_frames < LEVEL_BOX_FRAMES or not (
                self.texts.match("grew_to", raw) or self.texts.match("dex_added", raw))):
            self._wait(call, IDLE_STEP)
            call.idle_frames += IDLE_STEP
            return None
        call.idle_frames = 0
        self._tap(call, "A")
        return None

    def _turn_done(self, call: Call, scr: Screen, note: str | None = None) -> dict:
        self._sync_turns(call)
        played, run = self._turn_open, bool(call.goal.get("run"))
        if self._turn_open:                         # once per committed action, however many calls the turn took
            self._turn_open = False
            # without the game's counter: a refused RUN plays no turn
            if call.turn_ctr is None and not (run and not self._run_played(call)):
                self.conditions.end_turn()
        self._take_hits(call, True)        # before the preview: an unread move corrects the trackers it reads
        if run:                            # likewise: its `run` shows the tries, this one included
            self._run_try(call, {"status": "done", "reason": "turn"})
        st = self._battle_state()
        if played and st is not None:
            self._unread_lock(st)
        self._pp_mark(st)
        return self._res(call, "done", "turn", self._turn_summary(st, scr), note or self._log(call))

    def _observe(self, call: Call, text: str) -> None:
        self._sync_turns(call)      # first: a page read after the counter moved belongs to the next turn (its label)
        raw = " ".join(text.split())
        if not raw or (call.lines and call.lines[-1] == raw):
            return
        if raw.lower().startswith(MENU_TEXT):        # a menu's own text is not battle news
            self._last_page = raw
            return
        if LABEL_RE.fullmatch(raw):
            return
        call.quiet_frames = call.idle_frames = 0      # past the dedup above: a new line is appended below
        if raw == self._last_page:                    # a later call re-reads a page already observed (a retry after
            call.lines.append(raw)                    # a bridge error, a stale prompt): shown again, logged once
            return
        self._last_page = raw
        self._turn_starts += [(c, raw) for c in self.conditions.feed(raw) or []]
        self._queue_discovery(raw)
        if self._doubles():
            self.field_hits.turn = self.conditions.turn
            call.events += self.field_hits.feed(raw, self._field_snap())
        else:
            self.hits.turn = self.conditions.turn
            snap = self._hit_snap()
            evs = self.hits.feed(raw, snap)
            self._items_used += [e for e in evs if e["type"] == "battle_item"]
            for ev in evs:
                if ev["type"] in ("ko", "faint") and "cause" in ev["hit"]["unknown"]:
                    self._name_unread_move(ev, snap or {})
            call.events += evs
        self._watch_items(raw)
        call.lines.append(raw)
        self._battle_lines.append(raw)
        t = raw.lower()
        m = self.texts.match("grew_to", raw)
        if m and m.group(2).strip().isdigit():
            call.events.append({"type": "level_up", "mon": m.group(1), "level": int(m.group(2))})
        m = re.search(r"([^.!?…]+?) learned (.+?)!", raw)
        if m and not self.texts.match("trying_to_learn", raw) and "did not learn" not in t:
            ctx, self._learn_ctx = self._learn_ctx, None
            mon, learned = m.group(1).strip(), m.group(2).strip()
            forgot, why = self._forgot(mon, learned, ctx)
            call.events.append({"type": "move_learned", "mon": mon, "learned": learned, "forgot": forgot, "reason": why,
                                **self._learned_where(mon, learned)})

    def _pp_mark(self, st) -> None:
        """Both battlers' PP and HP at the action menu, the baseline of `_name_unread_move` and `_unread_moves`."""
        self._pp_base = {} if st is None else {
            k: (m.personality, {mv["name"]: mv["pp"] for mv in m.moves}, m.hp, m.item)
            for k, m in (("you", st.player), ("foe", st.foe))}
        self._pp_rows = {} if st is None else self._snap_rows(st)
        self._seen, self._turn_starts, self.hits.fails, self.hits.fail_of = None, [], [], None
        self._drowsy = {s for s in ("you", "foe") if "drowsy" in self.conditions.vol[s]}
        self.hits.settled(self._pp_rows)
        self._pp_turn, self._pp_line, self._turn_hits = self.conditions.turn, len(self._battle_lines), []

    def _pp_drop(self, side: str, mon) -> list[str]:
        """The moves of `mon`, on `side` since the last action menu, whose PP went down since then by its own use: none
        when a page told a Spite by the other side, which takes PP too."""
        base = self._pp_base.get(side)
        if mon is None or not base or base[0] != mon.personality \
                or TAKES_PP & self._told_moves()["foe" if side == "you" else "you"]:
            return []
        return [mv["name"] for mv in mon.moves if mv["pp"] < base[1].get(mv["name"], mv["pp"])]

    def _told_moves(self) -> dict[str, set[str]]:
        """{side: the moves (normalized) the pages since the last action menu said it used}; a side not known: both."""
        out: dict[str, set[str]] = {"you": set(), "foe": set()}
        for sent in (s for ln in self._battle_lines[self._pp_line:] for s in SPLIT.split(ln)):
            if (m := MOVE_RE.match(sent)) and not self._is_item(m.group(2).strip()):
                side = prefix_side(m.group(1), self.conditions.ours, {self.conditions.names["foe"]}) or "you"
                for s in ("you", "foe") if side == "unknown" else (side,):
                    out[s].add(normalize(m.group(2)))
        return out

    def _other_loss(self, side: str, st, acted: set[str]) -> bool:
        """The HP of `side`'s battler may have changed since the menu by more than a hit on it: its own move (anything
        but a plain hit can cost or heal HP: Substitute, recoil, a drain), Life Orb, or an end-of-turn effect."""
        def plain(name: str) -> bool:
            mv = self.tables.move(mid) if (mid := self.tables.move_id(name)) else None
            effect = getattr(mv, "effect_name", None)
            if mv and not mv.power and effect not in RAISE_COSTS_HP and EFFECT_MAP.get(effect or "", ("",))[0] in NO_HP_KINDS:
                return True
            return bool(mv and mv.power) and getattr(mv, "effect_name", None) in (None, "", "EFFECT_HIT")
        mon, opp = (st.player, st.foe) if side == "you" else (st.foe, st.player)
        return not all(map(plain, acted)) \
            or _n(mon.item or "") == "lifeorb" or bool(end_of_turn(
                side, mon, opp, self.conditions.export(), mechanics_field(st.field), rules_for(self.profile))["lines"])

    def _take_hits(self, call: Call, unread: bool, over: bool = False) -> list[dict]:
        """A single battle's hit records of this call; `unread`: with one for each move whose page was not read. `over`:
        the battle ended, its battlers may be gone from RAM."""
        seen = self._seen
        if unread and not over:
            call.events += self.hits.unread_faint("you") + self.hits.unread_faint("foe")
        new = self.hits.take_hits()
        if over:                           # that read may be of a battle already cleared
            self._seen = seen
        self._doubt_crits(new)
        self._turn_hits += new
        if unread:
            more = self._unread_moves(over)
            self._turn_hits += more
            new += more
        self._doubt_results(new)
        for h in new:
            if h["side"] == "you" and h["missed"] is None and self.conditions.streak["you"] is not None:
                self.conditions.streak["you"] = (normalize(h["move"]), 0)    # not known to have hit: our chain shows less
        call.hits += new
        return call.hits

    def _unread_moves(self, over: bool = False) -> list[dict]:
        """Hit records of the moves used since the last action menu that no page told (with instant text a "used" page can
        be skipped, a miss page with it): the one move whose PP went down (RAM), and the target's HP and status then and
        now. After a faint the battlers are the ones read at it (`_seen`): the next one, or none, is in RAM now."""
        seen = self._seen
        fell = seen is not None and not (seen.player.hp and seen.foe.hp)
        try:
            st = seen if over or fell else read_battle(
                self.client, self.profile, self.tables, was_in_battle=True) if self._pp_base else None
        except Exception:  # noqa: BLE001 - no RAM, no evidence
            st = None
        old = over or fell                 # not read at the turn's end: an HP that is the same proves nothing
        if st is None:
            return []
        if not self._pp_base:
            return []
        lost = {h["side"]: h for h in self._turn_hits if h["missed"] and h["move"] is None}    # a miss page alone
        rows = self._snap_rows(st)
        told = {h["side"] for h in self._turn_hits if h.get("move_source")}       # a KO's move, named by its PP
        used = self._told_moves()
        told |= {s for s, ms in used.items() if ms}
        out, mons = [], {"you": st.player, "foe": st.foe}
        drops = {s: self._pp_drop(s, m) for s, m in mons.items()}
        used = {s: used[s] | {normalize(n) for n in drops[s]} for s in used}
        for side, other in (("you", "foe"), ("foe", "you")):
            mon, tgt = mons[side], mons[other]
            if len(moves := drops[side]) != 1 or TAKES_PP & used[other] or side in told and side not in lost:
                continue
            c, mv = self.conditions, normalize(moves[0])
            c.last_move[side], c.first_move[side] = mv, c.first_move[side] or mv
            if side in lost:               # also after a "used" page: a second move would have taken PP too
                lost[side].update(move=moves[0], move_source="pp", unknown=[k for k in lost[side]["unknown"] if k != "move"])
                if c.streak[side] is not None:
                    c.streak[side] = (mv, 0)
                continue
            row = self.tables.move(self.tables.move_id(moves[0]))
            on_foe, name = target_of(row) not in NO_TARGET, tgt.nickname or tgt.name
            h = {"turn": self._pp_turn, "side": side, "attacker": mon.nickname or mon.name, "move": moves[0],
                 "target": name if on_foe else None, "damage": None, "hp_before": None, "hp_after": None, "crit": None,
                 "effectiveness": None, "missed": None, "multi_hit_index": None, "source": "move", "text": "",
                 "unknown": ["text", "crit", "effectiveness"], "move_source": "pp"}
            base = self._pp_base.get(other)
            # another record on the target, or another cause: whose change its HP shows is not known
            if row.power and on_foe and base and base[0] == tgt.personality and not any(
                    str(r["target"]).casefold().endswith(name.casefold()) for r in self._turn_hits) \
                    and not self._other_loss(other, st, used[other]) and (not old or tgt.hp < base[2]):
                # its berry is gone: the change is the net of the hit and the berry's heal, never the damage
                eaten = str(base[3] or "").casefold().endswith("berry") and not tgt.item
                h.update(hp_before=base[2], hp_after=None if eaten else tgt.hp)
                if tgt.hp < base[2]:
                    h.update(damage=None if eaten else base[2] - tgt.hp, missed=False)
                    h["unknown"] += [] if eaten else ["damage"]          # inferred: the drop since the menu
            if not row.power:
                self._status_landed(h, row, mv, self._pp_rows.get(other), rows[other], used[other])
            out.append(h)
        # a "But it failed!" page after a status move, its target changed by then: that move's when the other side's move
        # was read, so the page is not that one's (its Rest was already in RAM)
        if (r := self.hits.fail_of) and self._told_moves()[o2 := "foe" if r["side"] == "you" else "you"] \
                and not any(h["side"] == o2 for h in out):
            r.update(result="failed", missed=False, damage=0, text=f"{r['text']} {self.hits.fails.pop()}",
                     unknown=[k for k in r["unknown"] if k not in ("missed", "hp")])
            self.hits.fail_of = None
        # a "But it failed!" page of no move read: this turn's one unread move that did nothing we know of
        idle = [h for h in out if not h["damage"] and h.get("result") != "landed"]
        # nor can it be told whose the page is, when that move can also be what changed the target (its Rest, unread)
        r = self.hits.fail_of
        doubt = r and idle and idle[0]["side"] != r["side"] and self._other_cause(
            EFFECT_MAP[self._move_effect(r["move"])], r["side"], idle[0]["side"], rows, {normalize(idle[0]["move"])})
        if len(self.hits.fails) == 1 and len(idle) == 1 and not doubt:
            idle[0].update(result="failed", missed=False, damage=0, text=self.hits.fails[0],
                           unknown=[k for k in idle[0]["unknown"] if k != "text"])
        for h in out:
            h["unknown"] += [k for k, gone in (("missed", h["missed"] is None), ("hp", h["damage"] is None)) if gone]
            c, side, mv = self.conditions, h["side"], normalize(h["move"])
            if (chain := c.streak[side]) is not None:
                n = chain[1] + 1 if chain[0] == mv else 1
                c.streak[side] = (mv, 0 if h.get("result") == "failed" else n)
        return out

    def _unread_lock(self, st) -> None:
        """A foe in a Rollout chain that showed no move this turn, by page or PP: a locked use takes no PP and its page can
        be skipped. Counted as one more use, the most it can be (the preview takes the game's own count where it is read)."""
        chain, base = self.conditions.streak["foe"], self._pp_base.get("foe")
        if chain and chain[1] and base and base[0] == st.foe.personality and self._move_effect(chain[0]) == "EFFECT_ROLLOUT" \
                and not self._told_moves()["foe"] and not self._pp_drop("foe", st.foe) \
                and not any(h["side"] == "foe" and h["source"] == "move" for h in self._turn_hits):
            self.conditions.streak["foe"] = (chain[0], chain[1] + 1)

    def _doubt_results(self, hits: list[dict]) -> None:
        """Take back a status move's `result` that another cause of the same turn can explain: a status or stat drop that
        may be the target's own work or an ability's, a "But it failed!" page the other side's unread move may own."""
        used = self._told_moves()
        rows = self._snap_rows(self._seen) if self._seen else self._pp_rows
        for h in hits:
            if h["source"] != "move" or "result" not in h or h["side"] not in ("you", "foe"):
                continue
            other = "foe" if h["side"] == "you" else "you"
            unread = [x for x in self._turn_hits if x["side"] == other and x.get("move_source") == "pp"]
            if h["result"] == "failed":
                if h.get("move_source") or FAILED not in h["text"].lower() or not any(
                        x["missed"] is None and not x["damage"] for x in unread):
                    continue
                h["text"] = " ".join(s for s in SPLIT.split(h["text"]) if FAILED not in s.lower())
                h["damage"] = None
                h["unknown"].append("hp")
            else:
                spec = EFFECT_MAP.get(self._move_effect(h["move"]) or "")
                moves = used[other] | {normalize(x["move"]) for x in unread if x["move"]}
                if not spec or spec[0] not in ("status", "drop") or h.get("move_source") and h["text"] \
                        or not self._other_cause(spec, h["side"], other, rows, moves):
                    continue
                if len(SPLIT.split(h["text"])) > 1:        # its own page came after it: only what RAM adds is in doubt
                    del h["result"]
                    continue
            del h["result"]
            h["missed"] = None
            h["unknown"].append("missed")

    def _other_cause(self, spec: tuple, side: str, other: str, rows: dict, moves: set[str]) -> bool:
        """Something but the status move of `side` can have put `spec` (EFFECT_MAP) on `other`, which used `moves`."""
        ability = _n((rows.get(side) or {}).get("ability") or "")
        effects = {n: self._move_effect(n) for n in moves}
        if spec[0] == "status":
            return bool(moves) and spec[1] in STATUS_ABILITIES.get(ability, ()) \
                or STATUS_ITEMS.get(_n((self._pp_rows.get(other) or {}).get("item") or "")) == spec[1] \
                or spec[1] == "slp" and (other in self._drowsy or "EFFECT_REST" in effects.values()) \
                or any(EFFECT_MAP.get(e or "", ("",))[0] == "status" for e in effects.values()) \
                or any(STATUS_PAGE.search(ln) for ln in self._battle_lines[self._pp_line:])
        if moves and spec[1] == "spe" and ability in SPEED_ABILITIES:
            return True
        for n, e in effects.items():       # the target's own move may lower its stats: Close Combat, Shell Smash
            mv = self.tables.move(mid) if (mid := self.tables.move_id(n)) else None
            sec = getattr(mv, "secondary", None)
            if mv is None or (sec is None or any(x.get("self") for x in sec) if mv.power
                              else min(setup_stages().get(e or "", {"": 0}).values()) < 0):
                return True
        return False

    def _status_landed(self, h: dict, row, mv: str, was: dict | None, now: dict, theirs: set[str]) -> None:
        """Put `result` on the record of a status move whose page was not read: the page of the condition it starts, or
        its target's status or stat in RAM. Not when the other side used the same move."""
        name = mv.replace(" ", "_")
        page = next((p for c, p in self._turn_starts if c.split()[-1:] == [name]), None) if mv not in theirs else None
        worked = True if page else status_result(getattr(row, "effect_name", None), was, now)
        if worked is False and any(self._move_effect(n) in CURE_EFFECTS for n in theirs):
            worked = None
        if worked is not None:
            h["result"] = "landed" if worked else "failed"
        if worked:
            h["missed"] = False
        if page:
            h["text"], h["unknown"] = page, [k for k in h["unknown"] if k != "text"]

    def _unread_line(self, h: dict) -> str:
        """What is known of a record whose own page, or whose result, was not read."""
        mid = self.tables.move_id(h["move"]) if h["move"] else None
        same = h["hp_before"] is not None and h["hp_before"] == h["hp_after"] \
            and bool(mid and self.tables.move(mid).power)       # a status move takes no HP: that says nothing
        if "result" in h:
            row = {}
            if h["result"] == "failed" and (p := self._shown) and p["turn"] == h["turn"]:
                row = next((r for r in p["mine" if h["side"] == "you" else "theirs"]
                            if str(r.get("move")).casefold() == h["move"].casefold()), {})
            said = (f"it {'worked' if h['result'] == 'landed' else 'failed'} (page: {h['text']!r})" if h["text"] and h.get("move_source")
                    else f"it worked: {h['target']}'s status or stat changed" if h["result"] == "landed"
                    else f"{h['target']}'s status did not change (a miss, a block or no effect)"
                    + (f"; the preview said: {row['why']}" if row.get("works") is False and row.get("why") else ""))
            return f"{h['attacker']} used {h['move']}" \
                + (" (its PP went down)" if h.get("move_source") else "") + ": " + said
        what = f"{h['attacker'] or 'a Pokemon'}'s {h['move']} from two turns ago landed" if LANDED_RE.match(h["text"]) else \
            f"{h['attacker']} used {h['move']}"
        return (what + ("" if h["text"] else " (page not read; its PP went down)") + ": "
                + (f"{h['target']} lost {h['damage']} HP" if h["damage"] else
                   f"{h['target']} lost no HP and no page said why (a miss, a block or no effect)" if same
                   else "its result was not read"))

    def _doubt_crits(self, hits: list[dict]) -> None:
        """A hit above the most its preview row allowed without a critical hit, with no crit page read (it can be
        skipped): `crit` is unknown, not false (a stat change this turn can also be the cause)."""
        p = self._shown
        for h in hits:
            if not p or h["turn"] != p["turn"] or h["source"] != "move" or h["crit"] is not False \
                    or not h["move"] or (h["damage"] or 0) <= 0 or h["side"] not in ("you", "foe") \
                    or HURT_RE.match(h["text"]) or LANDED_RE.match(h["text"]):
                # a binding move's damage each turn: no hit, never a crit; a Future Sight landing: no row of this turn's
                continue
            target = str(h["target"]).casefold()
            if h["side"] == "you":
                rows, max_hp = (p["mine"], p["foe"][1]) if target == p["foe"][0].casefold() else ([], 0)
            elif target == p["you"][0].casefold():
                rows, max_hp = p["theirs"], p["you"][1]
            else:                          # switched in this turn
                inc = next((r for r in p["switch_ins"] if str(r.get("name")).casefold() == target and "theirs" in r), None)
                rows, max_hp = (inc["theirs"], int(inc["hp"].split("/")[1])) if inc else ([], 0)
            row = next((r for r in rows if r["move"].casefold() == h["move"].casefold()), None)
            top = upper_pct(row, "maxPct", None) if row else None
            if top is None:
                continue
            top = max(top, (row.get("x2_if_you_move_first") or {}).get("maxPct", 0))
            if h["side"] == "foe" and h.get("target_left"):       # Pursuit on our switch
                top = max(top, upper_pct(row.get("if_you_switch") or {}, "maxPct"))
            if h["damage"] > math.ceil(round(top * max_hp / 100, 6)):
                h["crit"] = None
                h["unknown"].append("crit")

    def _name_unread_move(self, ev: dict, snap: dict) -> None:
        """A KO (or faint) whose move text was never read: the other side's move from the best evidence left, said in
        `move_source`: "pp" (the one move whose PP went down since the action menu: RAM, exact), "lock" (Encore or a
        Choice lock: the only move it could use), "text" (its last move the text named); else unknown: ["move"]. A move whose page was read this turn has its own record,
        which the hit tracker did not take for this faint: it is not named."""
        hit, side = ev["hit"], {"ko": "foe", "faint": "you"}[ev["type"]]
        att = "you" if side == "foe" else "foe"
        try:
            st = read_battle(self.client, self.profile, self.tables, was_in_battle=True)
        except Exception:  # noqa: BLE001 - no RAM: the lock and the text are still evidence
            st = None
        mon = (st.player if att == "you" else st.foe) if st is not None else None
        move = source = None
        if any(h["side"] == att and h["source"] == "move" and h["turn"] == ev["turn"] and MOVE_RE.match(h["text"])
               for h in self._turn_hits + self.hits._closed):
            hit["unknown"] = [*hit["unknown"], "move"]
            return
        if len(dropped := self._pp_drop(att, mon)) == 1:
            move, source = dropped[0], "pp"
        if move is None:
            enc = self.conditions.vol[att].get("encore")
            lock = (enc.move if enc else None) or (choice_lock(mon, self.conditions, att) if mon else None)
            move, source = (lock, "lock") if lock else (self.conditions.last_move[att], "text")
        if not move:
            hit["unknown"] = [*hit["unknown"], "move"]
            return
        if mon is not None:              # the text trackers keep names lower-cased: the ROM's spelling
            move = next((mv["name"] for mv in mon.moves if mv["name"].casefold() == move.casefold()), move)
        who = snap.get(att) or {}
        hit.update(side=att, attacker=who.get("nickname") or who.get("species"), move=move, source="move",
                   move_source=source, unknown=[k for k in hit["unknown"] if k not in ("cause", "side")])
        ev["attacker"] = snap.get(att)
        ev["unknown"] = [k for k in ev["unknown"] if k != "attacker"] + (["attacker"] if not snap.get(att) else [])

    def _forgot(self, mon: str, learned: str, ctx: dict | None) -> tuple[str | None, str]:
        """(the move this learn replaced, reason) from evidence, whoever pressed the buttons: the learner's moves at
        its "Delete a move?" prompt against its moves now (party RAM), else the game's "X forgot Y." line, else what
        learn_move chose. "free slot" only when no prompt was raised for this learn (the game asks only at four)."""
        pend = self._pending_learn
        if not pend or (pend.get("move") or "").casefold() != learned.casefold() \
                or (pend.get("mon") or "").strip().casefold() != mon.casefold():
            return (ctx["forgot"], ctx["reason"]) if ctx else (None, "free slot")
        self._pending_learn = None
        why = ctx["reason"] if ctx else pend.get("reason") or "answered by hand (press_buttons)"
        try:
            now = self._mon_named(mon)
        except Exception:  # noqa: BLE001 - the text and learn_move's choice remain as evidence
            now = None
        if now is not None:
            names = {self.tables.move(i).name for i in now.moves if i}
            gone = [x for x in pend.get("moves") or [] if x not in names]
            if len(gone) == 1:
                return gone[0], why
        said = next((f.group(1).strip() for line in reversed(self._battle_lines)
                     if (f := re.search(rf"{re.escape(mon)} forgot (.+?)[.…]", line, re.I))), None)
        return said or (ctx["forgot"] if ctx else None), why

    def _learned_where(self, mon: str | None, learned: str | None) -> dict:
        """move_slot (the learned move's index in the learner's moves, party RAM) and the learner's personality for a
        move_learned event; None where the learner or the move cannot be read."""
        try:
            m = self._mon_named(mon)
            names = [self.tables.move(i).name.casefold() if i else None for i in m.moves] if m else []
        except Exception:  # noqa: BLE001 - the event is logged without them
            m, names = None, []
        want = (learned or "").casefold()
        return {"move_slot": names.index(want) if want in names else None,
                "personality": m.personality if m else None}

    def _queue_discovery(self, raw: str) -> None:
        """Pair the snapshot before this text with the one now when the text announced a condition whose RAM
        home is unknown."""
        events = [e for e in self.conditions.start_events
                  if e["kind"] != "confirm_status2" and wanted(self.profile, e)]
        self.conditions.start_events.clear()
        self._snap_events = (self._snap_events or []) + [(e, raw) for e in events]
        if not self._playing:
            self._pair_window()

    def _pair_window(self) -> None:
        """The window read of `_queue_discovery`, once for the pages of one `_play` (it is a live read)."""
        told, self._snap_events = self._snap_events, None
        if told is None or not self._snap_ok:
            return
        now = self._window()
        if told and now is not None and self._snap_before is not None:
            base = require(self.profile, "gBattleMons").addr - WINDOW_BEFORE
            for e, raw in told:
                if self.discovery.wants(e["name"]):
                    self.discovery.add(e, raw, base, self._snap_before, now)
        self._snap_before = now

    # -- stops --------------------------------------------------------------------------------
    def _prompt_stop(self, call: Call, scr: Screen) -> dict:
        kind = prompt_kind(scr.text, self.texts, scr.script_kind)
        extra: dict = {"prompt_kind": kind, "prompt_basis": scr.prompt_basis or "text", "text": scr.text.strip()}
        if kind == "learn_move":
            extra.update(self._learn_prompt(call, scr))
        if kind == "add_to_party":
            extra["answers"] = ADD_TO_PARTY_ANSWERS
        return self._res(call, "interrupted", "choice_prompt", self._basic(self._battle_state(), scr),
                         self._log(call), **extra)

    def _learn_prompt(self, call: Call, scr: Screen) -> dict:
        raw = " ".join(scr.text.split())
        move_name = self.texts.move_in("learn_which", raw)
        mon_name = None
        for line in reversed(call.lines):
            m = self.texts.match("trying_to_learn", line) or self.texts.match("grew_to", line)
            if m:
                mon_name = m.group(1).strip()
                break
        if mon_name is None and self._evo is None:   # a call that ended before the question; in a scene they are stale
            for line in reversed(self._battle_lines):
                t = flat(line)
                if "did not learn" in t or (not self.texts.match("trying_to_learn", line)
                                            and re.search(r"[^.!?…]+? learned .+?!", line)):
                    break                              # an answered question: the name before it is someone else's
                if m := self.texts.match("trying_to_learn", line):
                    mon_name = m.group(1).strip()
                    break
        out: dict = {"packet": None, "move": move_name}
        try:
            mon = self._mon_named(mon_name)
            evo = self._evo
            if mon is None and mon_name is None and evo and evo["personality"] is not None and scr.cb2 == evo["cb2"]:
                mon = self._mon_by_pers(evo["personality"])   # the scene's mon: "is trying to learn" is never logged
            # outside battle there is no log: a single 4-move mon, never after an evolution of unknown identity
            if mon is None and mon_name is None and not (evo and evo["personality"] is None):
                full = [m for m in self._party() if m and len([x for x in m.moves if x]) == 4]
                mon = full[0] if len(full) == 1 else None
            mid = self.tables.move_id(move_name) if move_name else None
            self._pending_learn = {"mon": mon.nickname if mon else mon_name, "move": move_name,
                                   "personality": mon.personality if mon else None,
                                   "moves": [self.tables.move(i).name for i in (mon.moves if mon else []) if i],
                                   "evo": bool(evo and scr.cb2 == evo["cb2"])}
            if mon is None or mid is None:
                out["packet_note"] = (f"no packet: mon {mon_name!r} / move {move_name!r} not resolved "
                                      f"(mon found: {mon is not None}, move id: {mid})")
            else:
                out["packet"] = move_learn_packet(mon, mid, self.tables)
        except Exception as e:  # noqa: BLE001 - the prompt must still be reported, nothing was pressed
            out["packet_note"] = f"packet failed: {type(e).__name__}: {e}"
        return out

    def _evolving_name(self, scr: Screen) -> str | None:
        """The party nickname X of "X is evolving" on screen (the longest when several match), or None. The party,
        not the text, names it: the pages before the line are glued to it and a name may hold a "."."""
        text = flat(scr.all_text)
        if "is evolving" not in text:
            return None
        names = [m.nickname.strip() for m in self._party() if m and m.nickname.strip()
                 and re.search(rf"(?:^|\W){re.escape(flat(m.nickname))} is evolving", text)]
        return max(names, key=len, default=None)

    def _other_evolving(self, scr: Screen) -> bool:
        """The screen opens the evolution scene of a Pokémon other than the one the agent decided for. A name the party
        does not confirm counts as another's (the player decides it), unless the decided one was unnamed too and its
        scene has not ended yet; after its end any "is evolving" sentence not seen at the decision is another's."""
        evo = self._evo
        if evo is None or "is evolving" not in flat(scr.all_text):
            return False
        if _said(scr, EVOLVING, evo.get("dotted", ())) - evo.get("seen", frozenset()):
            return True                 # an intro sentence not on screen at the decision; either buffer may keep a stale one
        name, nick = (self._evolving_name(scr) or "").casefold(), (evo["nick"] or "").strip().casefold()
        # shortcut: two members with the same displayed name evolving in one scene pass on the first's decision;
        # nicknames are unique in a run, so only a test run meets it
        if evo.get("ended"):            # after its end only the decided, named Pokémon's stale line is its own
            return not (name and name == nick)
        return name != nick

    def _evo_end(self, scr: Screen) -> bool:
        """The decided scene's end text is on screen and was not already there at the decision."""
        return bool(_said(scr, EVO_END, self._evo.get("dotted", ())) - self._evo.get("end_before", frozenset()))

    def _dotted(self) -> tuple[str, ...]:
        """Party nicknames and species names holding a "." (kept whole when a page is cut into sentences)."""
        try:
            return tuple(n for m in self._party() if m
                         for n in (m.nickname, str(self.tables.species(m.species).name)) if "." in n)
        except Exception:  # noqa: BLE001 - unread names are cut at their dot: a stop for the player, never a press
            return ()

    def in_evolution_scene(self) -> bool:
        """The evolution scene this actor stopped at is still on screen (read_state calls it "unknown"), so its
        learn-move question is the actor's, not the field's. Also when the screen shows the question this scene raised,
        whatever its callback2 (audit r4 #7: it may differ from the one at "is evolving"; cb2_seen keeps each read to
        settle that). Presses nothing."""
        if self._evo is None:
            return False
        scr, pend = self._screen(), self._pending_learn or {}
        self._evo.setdefault("cb2_seen", []).append(scr.cb2)
        if scr.cb2 == self._evo["cb2"]:
            return True
        # all_text can hold a stale battle line: on the menus or the overworld the question is the field's
        return bool(scr.mode not in FIELD_SCENE_EXITS and pend.get("evo") and prompt_kind(scr.all_text, self.texts) == "learn_move" and pend.get("move")
                    and any(flat(self.texts.move_in("learn_which", flat(t)) or "") == flat(pend["move"])
                            for t in (scr.text, scr.vartext)))

    def adopt_field_evolution(self, personality: int) -> dict:
        """use_item stopped at the learn-move texts of a field evolution scene (stone, Rare Candy) the agent allowed:
        take that scene over with a fresh _evo for the Pokémon the item was used on (any stale one is replaced) and
        drive it like a post-battle scene to its "Delete a move?" question, which comes back with the packet. Presses
        nothing when that Pokémon or the learn_move profile entries cannot be found; when the question or its packet
        is not reached, the adoption is dropped (learn_move will not answer there)."""
        call = self._begin({"type": "adopt_field_evolution", "personality": personality})
        self._evo = self._pending_learn = self._learn_ctx = None
        scr = self._screen()
        mon = self._mon_by_pers(personality)
        missing = learn_discovered(self.profile)
        if mon is None or missing:
            why = "not discovered yet: " + ", ".join(missing) if missing else f"no party Pokémon {personality:#x}"
            return self._res(call, "failed", "not_adopted", self._basic(None, scr), why + "; nothing was pressed")
        self._evo = {"cb2": scr.cb2, "nick": mon.nickname, "from": None, "to": None, "to_species": None,
                     "personality": personality, "decision": "allow", "field": True, "dotted": (d := self._dotted()),
                     "seen": _said(scr, EVOLVING, d), "end_before": _said(scr, EVO_END, d)}
        call.evo_mode = "allow"
        r = self._drive(call)
        if r.get("prompt_kind") != "learn_move" or not r.get("packet"):
            self._evo = None
        return r

    def _field_scene_end(self, call: Call, scr: Screen) -> dict:
        """An adopted field evolution scene handed back to the menus: the learn is over and no battle ended (no
        battle_end, no outcome). The menus are the caller's to close."""
        self._evo = self._pending_learn = self._learn_ctx = None
        return self._res(call, "done", "field_scene_closed", {"mode": scr.mode}, self._log(call),
                         observed_callback2=scr.cb2)

    def _evolution_stop(self, call: Call, scr: Screen) -> dict:
        nick = self._evolving_name(scr)
        extra: dict = {"observed_callback2": scr.cb2, "text": scr.all_text.strip(), "packet": None}
        info = {"cb2": scr.cb2, "nick": nick, "from": None, "to": None, "to_species": None, "personality": None,
                "dotted": (d := self._dotted()), "seen": _said(scr, EVOLVING, d), "end_before": _said(scr, EVO_END, d)}
        try:
            mon = self._mon_named(nick)
            if mon is None:
                extra["packet_note"] = f"no party Pokémon named {nick!r}"
            else:
                targets = sorted({e["target"] for e in self.tables.evolutions(mon.species)})
                extra["from"] = info["from"] = self.tables.species(mon.species).name
                extra["mon"] = mon.nickname
                info["personality"] = mon.personality
                if len(targets) == 1:
                    extra["to"] = info["to"] = self.tables.species(targets[0]).name
                    info["to_species"] = targets[0]
                    extra["packet"] = evolution_packet(mon, mon.species, targets[0], self.tables)
                elif targets:
                    extra["candidates"] = [self.tables.species(t).name for t in targets]
                    extra["packet"] = {"options": [evolution_packet(mon, mon.species, t, self.tables)
                                                   for t in targets]}
                else:
                    extra["packet_note"] = "no evolution entry for this species"
        except Exception as e:  # noqa: BLE001
            extra["packet_note"] = f"packet failed: {type(e).__name__}: {e}"
        self._evo = info
        return self._res(call, "interrupted", "evolution", self._basic(None, scr), self._log(call), **extra)

    def _on_other(self, call: Call, scr: Screen) -> dict | None:
        """callback2 is neither the battle nor the overworld."""
        allow = call.evo_mode == "allow"
        if self._evo is not None and scr.cb2 == self._evo["cb2"] and self._evo_end(scr):
            self._evo["ended"] = True               # the decided scene is over: a later "is evolving" is not its own
        if self._evo is not None and "is evolving" in flat(scr.all_text) and self._evolving_name(scr) is None \
                and None in self._party():
            self._wait(call, IDLE_STEP)             # a slot read mid-rewrite (the evolution writes it): unread, not another's
            return None
        if self._other_evolving(scr):
            return self._evolution_stop(call, scr)  # a second evolution after one battle: its own decision
        if scr.mode == "evolution" or "is evolving" in flat(scr.all_text):
            if allow and self._evo is not None:
                return self._evo_press(call, scr)
            return self._evolution_stop(call, scr)
        if allow and self._evo is not None and scr.cb2 == self._evo["cb2"]:
            return self._evo_press(call, scr)       # the same scene (animation, "evolved into", "stopped evolving")
        if scr.mode == "pokedex":
            self._tap(call, "A")           # the registration page: A only
            return None
        if scr.mode == "party_menu":
            kind = party_menu_kind(self.client, self.profile)
            if kind == "battle_lineup":     # both teams shown before a battle beside a partner: it closes by itself
                self._wait(call, IDLE_STEP)
                return None
            if kind == "choose_party":
                return self._res(call, "interrupted", "unknown_screen", self._basic(None, scr), SCREEN_NOTES[kind],
                                 observed_callback2=scr.cb2, screen=kind)
            if self._asks_sent_to_pc(scr):
                return self._res(call, "interrupted", "choose_sent_to_pc", self._basic(None, scr), SENT_TO_PC_HINT,
                                 observed_callback2=scr.cb2, party=self._party_list())
            if scr.double:
                return self._choose_switch_stop(call, scr)
            return self._res(call, "interrupted", "choose_switch", self._basic(None, scr), self._log(call),
                             observed_callback2=scr.cb2, party=self._party_list())
        if scr.mode == "bag" and call.text_after_move and self._sub_menu(scr) == "bag":
            # the turn played and a stray A on the next BAG (the cursor stays there after a ball) opened it
            back = self._to_action_menu(call, scr)
            return self._turn_done(call, back, "the turn is over and your next action can be chosen. The A that "
                                               "paged its last text also opened the battle bag; B closed it (no item used, "
                                               "no turn lost)") if back is not None else self._back_failed(call)
        if scr.mode == "naming_screen":    # the expected result of yes to "Give a nickname?"
            self.naming_open = True
            return self._res(call, "interrupted", "naming_keyboard", self._basic(None, scr),
                             "the naming keyboard is open: call nickname(name)", observed_callback2=scr.cb2)
        if scr.mode is None:
            # Battle end / return-to-field pass through transition callbacks for a few frames: press
            # nothing, and only call it unknown if it stays the same for UNKNOWN_FRAMES.
            if scr.cb2 not in call.transient:
                call.transient.append(scr.cb2)
            if call.unknown_cb != scr.cb2:
                call.unknown_cb, call.unknown_frames = scr.cb2, 0
            if call.unknown_frames < UNKNOWN_FRAMES:
                self._wait(call, IDLE_STEP)
                call.unknown_frames += IDLE_STEP
                return None
        return self._res(call, "interrupted", "unknown_screen", self._basic(None, scr), self._log(call),
                         observed_callback2=scr.cb2, screen=scr.mode, text=scr.all_text.strip())

    def _asks_sent_to_pc(self, scr: Screen) -> bool:
        """The open party menu is the one after yes to "Add X to your party?" (still the last battle text): an A there
        sends that Pokémon to the PC at once, with no submenu."""
        return scr.mode == "party_menu" and self.texts.match("add_to_party", flat(scr.text)) is not None

    def _evo_press(self, call: Call, scr: Screen) -> dict | None:
        """A inside the evolution scene, unless it shows the learn-move question: that one is the agent's."""
        if prompt_kind(scr.all_text, self.texts) in ("learn_move", "stop_learning"):
            if any(" ".join(t.split()) in call.stale for t in (scr.text, scr.vartext)):
                self._wait(call, IDLE_STEP)         # the question just answered is still in the buffer
                return None
            return self._prompt_stop(call, replace(scr, text=scr.all_text))
        self._tap(call, "A")
        return None

    # -- evolution decision -------------------------------------------------------------------
    def _evolution_decision(self, call: Call, action: dict) -> dict:
        choice = action["evolution"]
        scr = self._screen()
        if self._evo is None and scr.mode not in ("battle", "overworld") and "is evolving" in flat(scr.all_text):
            self._evolution_stop(call, scr)       # a scene no call stopped at (reached under another tool): identify it
            self._call = call                     # _evolution_stop's result is dropped: this call goes on
        on_scene = self._evo is not None and scr.mode != "battle" and scr.mode != "overworld" \
            and scr.cb2 == self._evo["cb2"]
        if choice not in ("allow", "cancel") or len(action) != 1:
            return self._res(call, "failed", "bad_action", self._basic(None, scr),
                             "evolution must be 'allow' or 'cancel'")
        if not on_scene:
            return self._res(call, "failed", "not_my_turn", self._basic(None, scr),
                             "no evolution scene is waiting for a decision")
        info = self._evo
        ev = {"type": "evolution", "decision": choice, "from": info["from"], "to": info["to"],
              "to_species": info["to_species"], "personality": info["personality"]}
        call.events.append(ev)
        info["decision"] = choice                   # learn_move inside this scene carries an "allow" on
        call.evo_mode = "allow"
        try:
            before = self._mon_by_pers(info["personality"]) if info["personality"] is not None else None
        except Exception:  # noqa: BLE001 - unread: the outcome is then said unknown
            before = None
        stopped = False
        if choice == "cancel":
            held = 0
            # never B past the decided scene, into another Pokémon's; stop holding at its end text
            while held < MAX_FRAMES and scr.cb2 == info["cb2"] and not self._other_evolving(scr) \
                    and not self._evo_end(scr):
                self._tap(call, "B", EVO_HOLD_STEP, 0)
                held += EVO_HOLD_STEP
                scr = self._screen()
            stopped = bool(_said(scr, "stopped evolving", info.get("dotted", ())) - info.get("end_before", frozenset()))
        r = self._drive(call)
        self._evo_outcome(r, ev, before, choice, stopped)
        return r

    def _evo_outcome(self, r: dict, ev: dict, before, choice: str, stopped: bool) -> None:
        """What the scene did, from the party RAM (the species and moves of the decided Pokémon), not what was asked:
        a cancel the game ignored is logged as the evolution it was; a move learned in the scene with no question
        (a free slot) gets its move_learned."""
        try:
            after = self._mon_by_pers(before.personality) if before is not None else None
        except Exception:  # noqa: BLE001
            after = None
        if after is not None:
            logged = {flat(e.get("learned") or "") for e in r["new_events"] if e.get("type") == "move_learned"}
            gone = [m for m in before.moves if m and m not in after.moves]
            for mid in after.moves:
                if mid and mid not in before.moves and flat(name := self.tables.move(mid).name) not in logged:
                    forgot = self.tables.move(gone[0]).name if len(gone) == 1 else None
                    r["new_events"].insert(len([e for e in r["new_events"] if e.get("type") != "hits"]),
                                           {"type": "move_learned", "mon": after.nickname, "learned": name,
                                            "forgot": forgot, "reason": "learned in the evolution scene",
                                            "move_slot": list(after.moves).index(mid), "personality": after.personality})
        if choice != "cancel":
            return
        if after is not None and after.species != before.species:
            evolved = True
            to = str(self.tables.species(after.species).name)
            ev.pop("decision")                      # it evolved: the log must not read as a cancel that worked
            ev.update(asked="cancel", evolved=True, to=to, to_species=after.species)
        elif stopped or (after is not None and r["status"] == "done"):
            evolved, to = False, None
            ev["evolved"] = False
        else:
            evolved, to = None, None
            ev.update(evolved=None, unknown=["evolved"])
        r["evolution"] = {"asked": choice, "evolved": evolved, "species": to}

    # -- end of battle ------------------------------------------------------------------------
    def _outcome(self, call: Call) -> str:
        lines = self._battle_lines or call.lines
        t = flat(" ".join(lines))
        partner = self._format == "partner"
        self._ended_by = None
        if ball_caught(t):
            return "caught"
        tx = self.texts
        if tx.any(LOST, t):
            return "lost"       # beside a partner too: the game prints it only once the partner has none left either
        party = self._party()
        unreadable = None in party       # a bad-checksum slot may be alive: HP cannot say "lost", nor "won" alone
        # beside a partner, all of ours fainted is no loss: the partner may finish the battle (owner's ruling: won)
        if not partner and party and not unreadable and all(m.hp <= 0 for m in party if not m.is_egg):   # an Egg never battles
            return "lost"
        if tx.match("got_away", t):
            return "ran"
        if tx.match("foe_fled", t):          # fallback: also a wild foe's Teleport, "Wild Abra fled from battle!"
            return "foe_fled"
        # the player's Teleport, Smoke Ball, Run Away; from the ROM's template a foe-prefixed user is the foe's. Per
        # page, as the faint lines: on the joined text the name runs back over a sentence ending in "."
        fled = [(k, m) for p in lines for k in PLAYER_FLED if (m := tx.match(k, flat(p)))]
        if fled:
            return "foe_fled" if any(tx.basis(k) == "rom" and self._foe_named(m) for k, m in fled) else "ran"
        began = {m.personality for m in self._own if m is not None and not m.is_egg}
        if not partner and not unreadable and began and not began & {m.personality for m in party}:
            return "unknown"     # the game took all of ours out of the party (its own Nuzlocke mode boxes the fallen): no win
        # per page ("Wild {name}\nfainted!"): a "." in "Mr. Mime" / "Mime Jr." cannot break it, nor a match span pages;
        # from the ROM's template, a foe-prefixed name in a wild battle; never one of our nicknames ("Wild Crab")
        ours = tuple(f"{flat(m.nickname)} fainted" for m in [*self._own, *party] if m is not None)
        if any((m := tx.match(k, flat(p))) and not flat(p).startswith(ours) and (
                tx.basis(k) == "fallback" or (not self._trainer and self._foe_named(m)))
               for p in lines for k in FAINTED) or tx.any(WON, t):
            return "won"
        # fast text can skip the faint page: the foe read at 0 HP after a hit is the same KO (one foe: not in doubles)
        if party and not unreadable and not self._doubles() and self.hits.fell_unread("foe"):
            return "won"
        # gBattleMons is cleared before the overworld returns, so only the kind seen during the battle is left: no
        # running from or Roar out of a trainer battle, so one ending without loss text and with a live party was won.
        # A wild battle ended by Roar/Whirlwind/Dragon Tail/Circle Throw prints no end text: the last move line tells.
        # shortcut: a forced-switch move that failed and was the last move line reads as an end; read gBattleOutcome once the profile has it
        used = [m for p in lines if (m := MOVE_RE.match(" ".join(p.split())))]
        try:
            forced = not self._trainer and used and self._move_effect(used[-1].group(2)) in FORCE_OUT_EFFECTS
        except Exception:  # noqa: BLE001 - a bad table read leaves the end unknown, never loses it
            forced = False
        if forced:
            self._ended_by = used[-1].group(2)
            return "foe_fled" if self._foe_named(used[-1]) else "ran"
        return "won" if self._trainer and party and not unreadable else "unknown"

    def _ended(self, call: Call) -> dict:
        outcome = self._outcome(call)
        reason = {"won": "battle_won", "lost": "battle_lost", "ran": "ran", "caught": "caught",
                  "foe_fled": "foe_fled", "unknown": "outcome_unknown"}[outcome]
        if outcome in ("won", "lost") and not self._doubles():
            call.events += self.hits.unread_faint("you") + self.hits.unread_faint("foe")
        elif self._doubles():
            call.events += self.field_hits.unread_faints()
        extra = {"ended_by": self._ended_by} if self._ended_by else {}
        call.events.append({"type": "battle_end", "outcome": outcome, "reason": reason}
                           | ({"unknown": ["outcome"]} if outcome == "unknown" else {}) | extra)
        if not self._doubles():
            self._take_hits(call, True, over=True)
        gs = self._reader(self.client, self.profile)
        hint = self._log(call)
        if getattr(gs, "mode", None) == "dialogue":     # in the order it happened: the battle's lines, then the message
            hint = (f"{hint}\n" if hint else "") + "dialogue open: advance_dialog to continue" \
                   + (f"\n{gs.text}" if gs.text else "")
        out = self._res(call, "done", reason, gs.summary(), hint, **extra)     # takes the last turn's hits: reset after it
        self._reset_battle()
        return out

    def _reset_battle(self) -> None:
        self.conditions.reset()
        self._battle_lines = []
        self._pp_base, self._pp_line, self._turn_hits, self._shown = {}, 0, [], None
        self._pp_rows, self._turn_starts, self._seen = {}, [], None
        self.hits.reset()
        self.field_hits.reset()
        self._format = None
        self._snap_before = None
        self._evo = self._pending_learn = self._learn_ctx = None
        self._turn_open = False
        self._turn_ctr = None
        self._last_page = None
        self._trainer = False
        self._items_used, self._items_unread = [], False
        self._items_ctx = None
        self._run_tries = 0

    def _check_new_battle(self) -> None:
        """A different gEnemyParty[0].personality than the last call saw, or another battle_start in the run's log (a
        rematch keeps the foe's personalities; any kind, so a trainer battle logged with an unread kind counts too), is
        a new battle: drop what a battle that was closed late (by the recorder, or ended under press_buttons) left
        behind."""
        try:
            led = self.run_ledger() if self.run_ledger else None
            # a reloaded ledger is a new object, same battle; a `nuz recover` load (even of this battle's start) is new
            key = None if led is None else (led.battle_starts, getattr(led, "recoveries", 0))
        except Exception:  # noqa: BLE001 - no ledger: the personality alone tells battles apart
            key = None
        # a late start, or one a grind wrote after the battle it handed back, is written by a call of the battle the
        # actor is already in: no reset mid-battle
        lb = led.last_battle if key is not None else {}
        if key is not None and self._battle_key not in (None, key) and (
                self._battle_key[1] != key[1] or not (lb.get("late") or lb.get("began_in"))):
            self._reset_battle()
        if key is not None:
            self._battle_key = key
        sym = self.profile.symbols.get("gEnemyParty")
        if sym is None:
            return
        try:
            pers = struct.unpack("<I", self.client.read(sym.addr, 4))[0]
        except Exception:  # noqa: BLE001
            return
        if pers and self._enemy_id not in (None, pers):
            self._reset_battle()
        if pers:
            self._enemy_id = pers
