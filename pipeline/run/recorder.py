"""Recorder: wraps each MCP play tool and turns the call into run-log events, shots and state.json.

Recording never changes the tool's own result fields; it only adds `event_ids` (and `record_error` when the
recording itself failed). `saves` is an optional hook object (Task 4): `checkpoint(kind, event_id) -> str | None`
is called as `checkpoint(event_type, event_id, kind=None)` (kind = wild|trainer for battle_start) just before a goal_start / battle_start event is written and its return value becomes the event's `save`.
"""

from __future__ import annotations

import copy
import json
import re
import traceback
from contextvars import ContextVar

from pipeline.nuzlocke.engine import BATTLE_TOOLS, PC_TOOLS, _mons, party_whole
from pipeline.nuzlocke.ledger import SHED_BIT, mon_key
from pipeline.nuzlocke.rules import badge_count
from pipeline.run.cast import CAST_TYPES, fold_cast, write_cast
from pipeline.run.events import EventLog
from pipeline.run.route import ROUTE_TOOLS, TRACE, RouteTrace
from pipeline.run.state import snapshot_from, write_state
from pipeline.battle.actor import ball_caught
from pipeline.battle.hits import LANDED_RE
from pipeline.battle.texts import FALLBACK, LOST, WON, load_texts
from pipeline.battle.preview import match_trainers
from pipeline.battle.screen import read_screen
from pipeline.battle.seats import BATTLER, target_name
from pipeline.state.reader import read_state
from pipeline.state.slots import LOG_FROM_ONE, to_zero


def _why(e: Exception) -> str:
    """A record_error's text: the exception and the file:line it was raised at (the traceback is not kept)."""
    last = (traceback.extract_tb(e.__traceback__) or [None])[-1]
    return f"{type(e).__name__}: {e}" + (f" ({last.filename.rsplit('/', 1)[-1]}:{last.lineno})" if last else "")


# tools that walk: their text is logged as dialogue only when the walk stopped for one
WALK_TOOLS = ("walk_to", "step", "travel_to", "find_encounter", "heal_at_center", "buy", "sell", *PC_TOOLS)
DIALOGUE_TOOLS = ("interact", "advance_dialog", "choose", *WALK_TOOLS)
BATTLE_HINT_PREFIX = "battle started:"
MOVE_EVENTS = ("level_up", "move_learned", "evolution", "tm_taught")
# the events that happen inside a battle: the first one after a battle_end begins the next battle (grind plays several)
IN_BATTLE = ("hits", "ko", "faint", "faint_unknown", "partner_faint", "battle_item", "battle_end")
NUMBER_KEYS = ("minPct", "maxPct", "expected_pct", "ko", "hit")
# The watchdog notices a stuck player, so progress is any fact in the log that something changed (live-run note 107):
# story and places, battles won, exp, the bag and money moved on purpose, a heal, an answer, even a death. Plus a first
# map_enter, a battle_end won or caught, and a save_game that saved (see _progress_kind). Not progress: failed or
# look-only calls, revisits, battles run from, party shuffles.
PROGRESS_TYPES = ("badge", "catch", "gift", "flag_set", *MOVE_EVENTS, "grind_session", "heal", "bought", "sold",
                  "item_used", "repel_used", "balls_received", "user_answer", "death", "whiteout", "run_end")
WATCHDOG_DEFAULT = 25
WATCHDOG_RECENT = 5   # goals the watchdog block names back to the player
TEMP_FLAGS = 0x20  # flags below this are temporary (cleared on map change)
POKENAV_OPEN = ("pokenav_open: the PokéNav is open: no tool drives it; use press_buttons (B backs out; A turns a "
                "call's pages and ends it after the last one); nothing was pressed")
# the start menu reads as a text box with a prompt (note 344): no tool but press_buttons acts on it
MENU_OPEN = "menu_open: the start menu is open: press_buttons([\"B\"]) closes it, then call again; nothing was pressed"
# set while a play tool runs: part(tool, args, result, preview) logs one inner call of it now (grind's battles)
PART: ContextVar = ContextVar("recorder_part", default=None)


def load_extracted(rom_id: str) -> dict:
    from pipeline import paths

    out = {}
    for name in ("bosses", "areas", "maps", "trainers"):
        try:
            out[name] = json.loads((paths.rom_dir(rom_id) / "extracted" / f"{name}.json").read_text())
        except (OSError, ValueError):
            out[name] = None
    from pipeline.world.place_names import load as load_names

    out["map_names"] = load_names(paths.rom_dir(rom_id) / "extracted")
    return out


NO_PRESS_FAILS = ("bad_action", "bad_target", "illegal_action", "not_my_turn", "no_ball", "rule_blocked")


def open_battle_log(events) -> dict | None:
    """The battle open at the end of `events` (a battle_start with no battle_end after it), or None: what the battle
    actor needs to rebuild its trackers after a server restart.
    {"turn": the turn it is on, "steps": [{"lines", "ended"}] one per logged battle call, in order,
     "complete": False when a battle call may have shown unlogged text, including raw input}.
    `lines` are the pages the actor fed its trackers (a page shown again at the start of the next call, with no action
    menu between, was not fed again: dropped); `ended` is a turn end (`end_turn`).
    A done/turn ends a turn when something was committed since the last one (a move, switch, item, ball or run, or hits
    were dealt; an advance or a prompt answer commits nothing); a hit carries the actor's count at the time, so the
    highest one seen is a floor (a floor above the count means a turn went unlogged)."""
    turn, committed, steps, complete, prev = None, False, [], True, None
    pending, logged = None, False          # a battle call's goal_start not closed yet; it wrote its turn event
    grind = False                          # a grind's goal_start not closed yet (it opens before its battles)
    for e in events:
        t, d = e.get("type"), e.get("data") or {}
        if t == "goal_start":
            if grind and turn is not None:
                complete = False           # the server died inside the grind playing this battle
            grind = d.get("tool") == "grind"
        elif t == "goal_end" and d.get("tool") == "grind":
            grind = False
        if t == "battle_start" or (t == "recovery" and turn is not None):
            # a `nuz recover` load starts the open battle afresh, as BattleActor._check_new_battle does (D-250)
            turn, committed, steps, complete, prev = 1, False, [], True, None
            pending = None
        elif t == "battle_end":
            turn = None
        elif turn is None:
            continue
        elif t == "manual_input" and (d.get("frame") is not None or d.get("operator")):
            complete = False
        elif t == "goal_start":
            if pending is not None:
                complete = False           # a battle call with no goal_end: the server died inside it
            pending, logged = d.get("tool") if d.get("tool") in BATTLE_TOOLS else None, False
        elif t == "goal_end" and d.get("tool") in BATTLE_TOOLS:
            if not logged and d.get("status") not in ("done", "interrupted") and d.get("reason") not in NO_PRESS_FAILS:
                complete = False           # failed (or raised) after pressing: its text was never logged
            pending = None
        elif t == "turn":
            logged = True
            hit_turns = [h["turn"] for h in d.get("hits") or [] if isinstance(h, dict) and isinstance(h.get("turn"), int)]
            if max(hit_turns, default=turn) > turn:
                complete = False
            turn = max([turn, *hit_turns])
            action = d.get("action") if isinstance(d.get("action"), dict) else {}
            committed = committed or bool(hit_turns) or d.get("tool") == "catch" or (
                d.get("tool") == "battle_turn" and not action.get("advance"))
            # `lines`: the pages fed when the text is a hint; a failed call without them (logged before) fed unlogged pages
            failed = d.get("status") == "failed" and "lines" not in d
            complete = complete and not failed
            lines = list(d["lines"]) if "lines" in d else [] if failed else _lines(d.get("text"))
            if lines and prev is not None and lines[0] == prev:
                lines = lines[1:]          # BattleActor._observe: the last page re-read by the next call
            ended = committed and d.get("reason") == "turn"
            if ended:
                turn, committed = turn + 1, False
            steps.append({"lines": lines, "ended": ended})
            prev = None if ended else (lines[-1] if lines else prev)   # the action menu's prompt resets the page
    return None if turn is None else {"turn": turn, "steps": steps, "complete": complete}


def _from0(tool, d: dict) -> dict:
    """``d`` as the log writes it: a field or PC tool's slots and boxes counted from 0 (`slots_from: 0`); else as is."""
    keys = LOG_FROM_ONE.get(tool, ())
    return to_zero(d, keys) if any(k in d for k in keys) else d


def _lines(text) -> list[str]:
    return [ln.strip() for ln in (text or "").split("\n") if ln.strip()]


WALK_SAID = re.compile(r'on screen: "(.*)"(?=; |$)', re.S)      # a walk's stop hint quoting the screen


def _said(tool, out) -> list[str]:
    """The game's own lines in a call's text or hint, for its `dialogue` event: the tool's own messages never are
    (the naming keyboard's, the hatch and unknown-screen advice, the battle hint, a walk's stop hint around what it
    quotes from the screen)."""
    from pipeline.exec.dialogue import HATCH_PROMPT_HINT, SCREEN_HINTS, UNKNOWN_SCREEN_HINT
    from pipeline.exec.hatch import HAND_STEPS
    from pipeline.state.reader import CALL_UNREAD
    # the naming keyboard's hint is the tool's alone: only the pages it read (`text`)
    raw = out.get("text") or ("" if out.get("reason") == "naming_keyboard" else out.get("hint")) or ""
    if tool in WALK_TOOLS and (m := WALK_SAID.search(raw)):
        raw = m.group(1)
    own = (HATCH_PROMPT_HINT, UNKNOWN_SCREEN_HINT, *SCREEN_HINTS.values(), HAND_STEPS, CALL_UNREAD, "the hatch scene did not reach its nickname question",
           "this looks like an Egg hatching")
    return [ln for ln in _lines(raw) if not ln.startswith((BATTLE_HINT_PREFIX, "entered map"))
            and not any(o in ln for o in own)]


def _party_ids(state, shed=frozenset()) -> list:
    """mon_key per party member: a Shedinja shares its Ninjask's personality, so it keys apart (D-136)."""
    return [mon_key(m.personality, m.species, shed) for m in getattr(state, "party", []) or [] if hasattr(m, "personality")]


def _species_changes(before, after, shed=frozenset()) -> set:
    """{(personality, species before, species after)} of the party members, matched by mon_key (a Shedinja apart from
    its Ninjask), whose species changed between the two states."""
    def key(m):
        return mon_key(m.personality, m.species, shed)
    was = {key(m): m.species for m in getattr(before, "party", None) or [] if hasattr(m, "personality")}
    return {(m.personality, was[key(m)], m.species) for m in getattr(after, "party", None) or []
            if hasattr(m, "personality") and key(m) in was and was[key(m)] != m.species}


def _evolved(before, after, shed=frozenset()) -> tuple | None:
    """The one party member whose species changed (as _species_changes); None when none or several did."""
    hit = _species_changes(before, after, shed)
    return next(iter(hit)) if len(hit) == 1 else None


class Recorder:
    TRANSITION_POLL = (20, 24)  # (reads, emulator frames between): the battle intro keeps cb2 unknown for a moment
    texts = FALLBACK            # the battle text rules (texts.py), the run's ROM's once __init__ loads them

    def __init__(self, client, profile, tables, run, *, extracted=None, saves=None, reader=None, log=None, screen_reader=None, engine=None):
        self.engine = engine
        self._over_cap: list = []
        self._blocks: dict = {}                # state.json bag/team/pc: last good value of each
        self._lookup_ex = None                 # Extracted of the run's ROM, built on first use
        self._collect: list | None = None      # events derived during the current call (handed to the engine)
        self.client, self.profile, self.tables, self.run = client, profile, tables, run
        self.saves = saves
        self._reader = reader or read_state
        self._screen = screen_reader or read_screen
        if engine is not None and getattr(engine, "battle_kind_reader", 0) is None:
            engine.battle_kind_reader = self._live_battle_kind     # the late catch judge reads wild or trainer first
        if engine is not None and getattr(engine, "active_reader", 0) is None:    # who of ours is on the field
            engine.active_reader = self._ours_on_field
        if engine is not None and getattr(engine, "exp_species_reader", 0) is None:
            engine.exp_species_reader = self._exp_species
        self.extracted = extracted if extracted is not None else (load_extracted(run.rom_id) if run else {})
        self.texts = load_texts(run.rom_id) if run else FALLBACK
        self.log = log
        self._visited: set | None = None
        self._preview = None
        self.switch_ins_reader = None          # () -> (compact rows, full rows) of the last turn result (the actor's)
        self._battle_data: dict | None = None  # data of that battle_start (kind, trainer)
        self._open_battle: str | None = None   # id of the battle_start with no battle_end yet
        # (personality, to_species) of every evolution logged: the party-diff net never logs one twice (None: unnamed)
        self._evos_logged: set = set()
        self._evo_base = None      # the last field state the evolution net judged: a scene can play between calls (604)
        self._kos = 0                          # foe `ko` events logged in the open battle
        self._ball_caught = False              # a logged turn of the open battle showed the "Gotcha! X was caught!" text
        self._items_lost: list | None = []            # held_items_lost of the battles this call ended
        self._start_foes: set = set()          # foe personalities of the latest battle_start
        self._ended_foes: set = set()          # those of the battle that just closed, until a call ends out of battle
        self._seeded_start = False             # the log already has a goal_start (its map is in _visited)
        self.last_state = None
        self._seen_id: str | None = None       # last event id this recorder's derived state covers
        self._stale = False                    # in-memory state (recorder or ledger) may not match the log: re-derive
        self._cast_members: dict | None = None  # the cast fold so far; None = fold from the whole log
        self._cast_id: str | None = None       # last event id folded into _cast_members
        self._cast_dirty = False               # a cast-touching event was written since cast.json was last built
        self._sprites = None                   # sprites.json of the run's ROM, loaded once
        self._goals_since = 0                  # goal_end events since the last progress event
        self._last_progress: str | None = None
        self._last_kind: str | None = None     # what that progress was (event type)
        self._recent: list[str] = []           # the last WATCHDOG_RECENT goals since it, "tool status/reason"

    # -- plumbing -------------------------------------------------------------------------------
    def _open(self) -> EventLog:
        if self.log is None:
            self.log = EventLog(self.run.dir / "events.jsonl")
        self.log.open()
        if self._visited is None or self._stale or self.log.last_id() != self._seen_id:
            self._rebuild()  # first use, or another writer (e.g. `nuz recover`) appended since we last looked
            if self.engine is not None:
                self.engine.reload()  # engine and recorder must fold the same log
        return self.log

    def _rebuild(self) -> None:
        """Recorder state lives in events.jsonl: visited maps, the open battle and its last preview."""
        visited: set = set()
        open_battle = None
        preview = None
        seeded = False
        self._goals_since, self._last_progress, self._last_kind, self._recent = 0, None, None, []
        for e in self.log.tail(10**9):
            t, data = e.get("type"), e.get("data") or {}
            self._track(t, data, e["id"])
            # live, a call that ends out of battle empties them; the log shows that as a map change or the end of a
            # call that never ends at a closed battle's leftover screen (a battle tool, grind, advance_dialog)
            if t == "map_enter" or (t == "goal_end" and data.get("tool") not in (*BATTLE_TOOLS, "grind", "advance_dialog")):
                self._ended_foes = set()
            if t == "map_enter" and data.get("to"):
                visited.add(tuple(data["to"]))
            elif t == "goal_start" and not seeded and e.get("map"):
                visited.add(tuple(e["map"]))
                seeded = True
            elif t == "goal_start":
                seeded = True
            elif t == "battle_start":
                open_battle, preview, self._battle_data = e["id"], None, data
            elif t == "battle_info" and open_battle and data.get("battle_start") == open_battle and self._battle_data:
                self._battle_data = {**self._battle_data, **{k: data[k] for k in ("trainer", "trainer_basis") if k in data}}
            elif t == "battle_end":
                open_battle, preview = None, None
            elif t == "turn" and open_battle and data.get("preview_after"):
                preview = data["preview_after"]
        self._visited, self._open_battle, self._seeded_start = visited, open_battle, seeded
        self._cast_dirty = True  # another writer may have appended cast events
        self._seen_id, self._stale = self.log.last_id(), False
        if preview is not None:
            self._preview = preview

    def _map_name(self, g, n):
        named = (self.extracted.get("map_names") or {}).get(f"{g}.{n}")
        if named:                        # an indoor map's own name ("Rustboro City: Gym"); `_town` keeps the town
            return named["name"]
        for m in (self.extracted.get("maps") or []):
            if m.get("group") == g and m.get("num") == n:
                return m.get("mapsec_name")
        return None

    def _town(self, g, n):
        """The town (region-map section) of a map: what map_name was before indoor maps got their own names."""
        named = (self.extracted.get("map_names") or {}).get(f"{g}.{n}")
        return named["town"] if named else self._map_name(g, n)

    def _emit(self, type, data, state=None, *, source="tracker", shot=False, kind=None, battle_kind=None, milestone=None, ids=None, **kw) -> str:
        log = self.log
        extra = {}
        if state is not None:
            extra = dict(frame=state.frame, map=[state.map_group, state.map_num],
                         map_name=self._map_name(state.map_group, state.map_num),
                         town=self._town(state.map_group, state.map_num),
                         xy=[state.x, state.y],
                         # the rules' guarded count (D-133): a bad read of 8 badges never stamps segment 8; a badge
                         # event opens its own segment, as the ledger only rises once it is applied
                         segment=(data or {}).get("badge") if type == "badge" else
                         badge_count(state) if self.engine is None else self.engine._badges(state))
        extra.update(kw)
        if type in ("catch", "gift") and isinstance(data, dict):
            data.update(self._look_of(data, state))   # in place: the rules fold the dict they handed over, as logged

        def prepare(eid) -> dict:
            """Run under the log's lock with the event's real id, so the shot and save files are named after it
            even when another writer (`nuz recover`, a cheat) appends at the same time."""
            got = {}
            if shot:
                got["shot"], got["shot_error"] = self._shot(eid)
            if kind and self.saves is not None:
                try:
                    got["save"] = self.saves.checkpoint(kind, eid, kind=battle_kind)
                except Exception:  # noqa: BLE001 - a save failure must not lose the event
                    got["save"] = None
            if milestone and self.saves is not None:
                try:
                    got["save"] = self.saves.milestone(eid, milestone)
                except Exception:  # noqa: BLE001
                    got["save"] = None
            return got

        eid = log.append(type, data, source=source, prepare=prepare,
                         **{k: v for k, v in extra.items() if v is not None or k == "segment"})
        if type in CAST_TYPES:
            self._cast_dirty = True
        self._track(type, data, eid)
        if self._collect is not None:
            self._collect.append({"id": eid, "type": type, "data": data})
        if self._seen_id is not None and int(eid[1:]) != int(self._seen_id[1:]) + 1:
            self._stale = True  # someone else appended in between: re-derive on the next call
        self._seen_id = eid
        if ids is not None:
            ids.append(eid)
        return eid

    def _track(self, type, data, eid) -> None:
        """Watchdog counters: progress resets them, every goal_end (failed ones too) counts."""
        if type == "battle_start":
            self._kos, self._ball_caught = 0, False
            self._start_foes = {o.get("personality") for o in (data or {}).get("opponent") or []
                                if isinstance(o, dict)} - {None}
            self._ended_foes = set()
        elif type == "battle_end":
            self._ended_foes = self._start_foes
        elif type == "turn" and ball_caught(" ".join(map(str, [(data or {}).get("text") or "",
                                                               *((data or {}).get("lines") or [])]))):
            self._ball_caught = True   # the pages read: a failed call's `text` is its hint, not the ball's line
        elif type == "ko":
            self._kos += 1
        d = data or {}
        if (type in PROGRESS_TYPES or (type == "map_enter" and d.get("first_visit"))
                or (type == "battle_end" and d.get("outcome") in ("won", "caught"))
                or (type == "goal_end" and d.get("tool") == "save_game" and d.get("status") == "done")):
            self._goals_since, self._last_progress, self._last_kind, self._recent = 0, eid, type, []
        elif type == "goal_end":
            self._goals_since += 1
            why = "/".join(str(x) for x in (d.get("status"), d.get("reason")) if x)
            self._recent = [*self._recent, f"{d.get('tool')} {why or 'no status'}"][-WATCHDOG_RECENT:]

    def _watchdog(self, state, ids) -> dict | None:
        """Called after a goal_end: the block for the tool result once over budget, one `watchdog` event per crossing."""
        rules = getattr(self.engine, "rules", None)
        budget = getattr(rules, "watchdog_goals", WATCHDOG_DEFAULT)
        if self._goals_since <= budget:
            return None
        since = f"{self._last_kind} {self._last_progress}" if self._last_progress else "the run's start"
        # only what the log holds is known: exp with no level-up, or a step no tool logged, is not seen here
        hint = (f"{self._goals_since} calls since the last progress in the log ({since}); since then the log has no "
                f"battle won or caught, catch, gift, badge, level-up, move, evolution, item bought, sold or used, heal, "
                f"save, story flag or first visit to a map (what no tool logged is not seen here). "
                f"Last {len(self._recent)}: {'; '.join(self._recent)}. If the same call keeps failing, read its hint "
                "and change approach; call ask_user only for a rules doubt or a wall no tool gets past.")
        block = {"goals_since_progress": self._goals_since, "last_progress_event": self._last_progress,
                 "last_progress_kind": self._last_kind, "recent": list(self._recent), "hint": hint}
        if self._goals_since == budget + 1:
            self._emit("watchdog", dict(block, budget=budget), state, ids=ids)
        return block

    def emit(self, type, data, *, source="tracker", state=None, shot=False, milestone=None, ids=None) -> str:
        """Public write path (the rules engine uses it): save and shot are decided before the append, and the
        recorder's last-seen id stays in step so the next call does not rebuild."""
        if self.log is None or self._visited is None:
            self._open()
        return self._emit(type, data, state, source=source, shot=shot, milestone=milestone, ids=ids)

    def _shot(self, eid: str) -> tuple[str | None, str | None]:
        """(path, error): a failed shot never loses the event or stops play."""
        try:
            d = self.run.dir / "shots"
            d.mkdir(parents=True, exist_ok=True)
            self.client.screenshot(d / f"{eid}.png")
            return f"shots/{eid}.png", None
        except Exception as e:  # noqa: BLE001 - screenshots are best effort
            return None, f"{type(e).__name__}: {e}"

    def _look_of(self, data, state) -> dict:
        """gender, shiny and the starting moves of a new party member, read from the state after the call."""
        if "shiny" in data:
            return data
        mon = next((m for m in getattr(state, "party", None) or [] if getattr(m, "personality", None) == data.get("personality")
                    and data.get("personality") is not None), None)
        if mon is None and data.get("where") == "box" and data.get("personality") is not None and self.engine is not None:
            mon = self.engine.boxed_mon(data["personality"])
        from pipeline.battle.state import NATURES, _gender
        if mon is None:   # sent to the PC, unread: gender from the event's personality; shiny needs the trainer id
            out = {**data, "shiny": None, "unknown": [*data.get("unknown", []), "shiny"]}
            try:
                out["gender"] = _gender(data["personality"], self.tables.species(data["species"]).gender_ratio)
            except Exception:  # noqa: BLE001
                out["gender"], out["unknown"] = None, [*out["unknown"], "gender"]
            return out
        out = {**data, "shiny": getattr(mon, "shiny", None)}
        if isinstance(getattr(mon, "nature", None), int):   # the effective nature (a Mint's), not personality % 25
            out["nature"] = NATURES[mon.nature % 25]
        try:
            out["gender"] = _gender(mon.personality, self.tables.species(mon.species).gender_ratio)
        except Exception:  # noqa: BLE001
            out["gender"], out["unknown"] = None, [*data.get("unknown", []), "gender"]
        try:
            out["moves"] = [self.tables.move(i).name for i in mon.moves if i]
        except Exception:  # noqa: BLE001
            pass
        return out

    def _moves_read(self, state, ids) -> None:
        """`moves_read` {personality, species, moves} for each party member of the cast whose moves (party RAM) differ
        from the cast's: a move tutor or the move relearner finished by hand, a learn whose learner went unnamed,
        a test cheat. The cast then holds what the Pokémon knows."""
        party = [m for m in getattr(state, "party", None) or []
                 if hasattr(m, "moves") and hasattr(m, "personality") and not getattr(m, "is_egg", False)]
        if not party or getattr(state, "mode", None) == "unknown":
            return
        try:
            members = self._fold_cast()
            shed = getattr(self.engine, "shed", frozenset())
            for m in party:
                c = members.get(f"{mon_key(m.personality, m.species, shed):08x}")
                moves = [self.tables.move(i).name for i in m.moves if i]
                if c is not None and moves and sorted(map(str.casefold, map(str, c["moves"]))) != sorted(map(str.casefold, moves)):
                    self._emit("moves_read", {"personality": m.personality, "species": m.species, "moves": moves},
                               state, ids=ids)
        except Exception:  # noqa: BLE001 - a failed read or fold: the cast stays as its events left it
            pass

    def _fold_cast(self) -> dict:
        """The cast fold, brought up to the log's last event (kept between calls)."""
        if self._sprites is None:
            from pipeline import paths
            try:
                self._sprites = json.loads((paths.rom_dir(self.run.rom_id) / "extracted" / "sprites" / "sprites.json").read_text())
            except (OSError, ValueError):
                self._sprites = {}
        evs = self.log.since(self._cast_id if self._cast_members is not None else None)
        if self._cast_members is None:
            self._cast_members = {}
        if evs:
            self._cast_id = evs[-1]["id"]
        try:
            return fold_cast(self._cast_members, evs, self._sprites, lambda i: self.tables.move(i).name,
                             getattr(self.engine, "shed", frozenset()), lambda i: self.tables.species(i).name,
                             self._gender_of)
        except BaseException:
            self._cast_members = None  # the fold may be half applied: next time rebuild from disk
            raise

    def _gender_of(self, personality, species):
        from pipeline.battle.state import _gender
        return _gender(personality, self.tables.species(species).gender_ratio)

    def _write_cast(self) -> None:
        if not self._cast_dirty:
            return
        members = self._fold_cast()
        write_cast(self.run.dir, [], self._sprites, members, lambda i: self.tables.move(i).name,
                   getattr(self.engine, "shed", frozenset()), lambda i: self.tables.species(i).name, self._gender_of)
        self._cast_dirty = False

    def screenshot(self, note: str = "") -> dict:
        if self.run is None:
            return {"status": "failed", "reason": "no_run", "hint": "no active run"}
        self._open()
        try:
            st = self._read()
            eid = self._emit("screenshot", {"note": note}, st, source="claude", shot=True)
            self._write_state(st, None, eid)
            ev = self.log.tail(1)[0]
            out = {"status": "done", "event_id": eid, "shot": ev.get("shot")}
            if ev.get("shot_error"):
                out["shot_error"] = ev["shot_error"]
            return out
        except Exception as e:  # noqa: BLE001
            return {"status": "failed", "reason": "record_error", "hint": f"{type(e).__name__}: {e}"}

    def _resolve(self, name, state) -> int | None:
        """Personality of the party mon a battle text names: nickname first, then species; None when not unique."""
        n = str(name or "").strip().casefold()
        party = [m for m in getattr(state, "party", None) or [] if hasattr(m, "personality")]
        for pick in (lambda m: (m.nickname or "").strip().casefold(), lambda m: self._species_name(m)):
            hit = [m.personality for m in party if n and pick(m) == n]
            if len(hit) == 1:
                return hit[0]
            if hit:
                return None
        return None

    def _species_name(self, m) -> str:
        try:
            return str(self.tables.species(m.species).name).casefold()
        except Exception:  # noqa: BLE001
            return ""

    def _read(self):
        try:
            st = self._reader(self.client, self.profile)
            self.last_state = st
            return st
        except Exception:  # noqa: BLE001
            return None

    def _ours_on_field(self) -> dict | None:
        """{seat: personality} of our battlers: "left"/"right" in a double battle, None in a single one; None unread."""
        from pipeline.battle.state import read_battle, read_field
        fs = read_field(self.client, self.profile, self.tables)
        if fs is not None:
            return {pos: getattr(fs.battlers[b], "personality", None) for pos, b in (("left", 0), ("right", 2))}
        bs = read_battle(self.client, self.profile, self.tables)
        return None if bs is None or bs.player is None else {None: bs.player.personality}

    def _exp_species(self, foes: list, team: list) -> list[set]:
        """grind.exp_species of each foe, the battlers read once."""
        from pipeline.battle.state import read_battlers
        from pipeline.exec.grind import exp_species
        on = read_battlers(self.client, self.profile, self.tables)
        return [exp_species(f, on, self.tables, team) for f in foes]

    def _live_battle_kind(self) -> str | None:
        """wild | trainer from gBattleTypeFlags; None when it cannot be read."""
        t = self._screen(self.client, self.profile).is_trainer
        return None if t is None else ("trainer" if t else "wild")

    def _battle_kind(self, out) -> tuple[str | None, str | None]:
        """(kind, trainer) of the battle that just began: kind from gBattleTypeFlags, trainer from the intro text."""
        kind = None
        try:
            kind = self._live_battle_kind()
        except Exception:  # noqa: BLE001
            pass
        trainer = self._intro_name(out)
        if kind is None and trainer:
            kind = "trainer"
        return kind, trainer

    def _intro_names(self, out) -> list[str]:
        """The trainers a call's intro page names: "X would like to battle", or "X and Y want to battle" (two
        trainers); [] when none. The page starts on its own line (the line before, an HP bar's "Makuhita♂", is no
        part of a name) and may wrap: the names are taken from the phrase's line and, when that holds no name (or
        only one of two), from at most two lines before it. From the ROM's template: the fewest lines, ending on this
        one, that the whole template matches, its class and name placeholders giving each trainer."""
        lines = _lines(out.get("text") or out.get("hint"))
        if m := self.texts.match("challenged_by", " ".join(lines)):     # "You are challenged by X and Y!"
            return [n.strip() for n in m[1].split(" and ")]
        for k, ln in enumerate(lines):
            for key in ("trainer_intro", "two_trainers_intro"):
                if self.texts.basis(key) == "rom" and (names := self._intro_rom(key, lines[max(0, k - 2):k + 1])):
                    return names
            m = None if self.texts.basis("trainer_intro") == "rom" else self.texts.match("trainer_intro", ln)
            two = m is None
            if two and self.texts.basis("two_trainers_intro") == "fallback":
                m = self.texts.match("two_trainers_intro", ln)
            if not m:
                continue
            name = ln[:m.start()].strip()
            back = k
            while back > 0 and k - back < 2 and (not name or (two and " and " not in f" {name} ")):
                back -= 1
                name = f"{lines[back]} {name}".strip()
            if two:
                a, _, b = name.partition(" and ")
                return [a.strip(), b.strip()] if a.strip() and b.strip() else []
            return [name] if name[:1].isupper() else []
        return []

    def _intro_rom(self, key: str, lines: list[str]) -> list[str]:
        """The trainers the ROM's intro template `key` names in the last of `lines` (a class and a name placeholder
        per trainer), from the fewest lines that hold the whole template; [] when it does not match."""
        for j in range(len(lines) - 1, -1, -1):
            w = " ".join(lines[j:])
            if (m := self.texts.match(key, w)) and m.re.groups >= 2:
                names = [w[m.start(i):m.end(i + 1)].strip() for i in range(1, m.re.groups, 2)]
                return names if all(n[:1].isupper() for n in names) else []
        return []

    def _intro_name(self, out) -> str | None:
        """The intro page's trainer, or both of a two-trainer battle joined by " and "; None when it names none."""
        return " and ".join(self._intro_names(out)) or None

    def _trainer_by_party(self, foes) -> dict:
        """{trainer, trainer_id, trainer_basis: "party"} when the ROM's trainer data has one name for this foe party
        (preview.match_trainers, as trainer_items matches it), else {}: two trainers sharing it are never guessed.
        A two-trainer battle (the second's party starts at enemy slot 3, as the game builds it): {trainer: "A and B",
        trainers, trainer_ids, trainer_basis: "party"} when each half has one name, as trainer_items(two=True) splits it."""
        if (one := self._one_trainer(foes)) or not foes or any(getattr(m, "slot", None) is None for m in foes):
            return one
        halves = [self._one_trainer([m for m in foes if (m.slot >= 3) == second]) for second in (False, True)]
        if not all(halves):
            return {}
        names = [h["trainer"] for h in halves]
        return {"trainer": " and ".join(names), "trainers": names, "trainer_ids": [h["trainer_id"] for h in halves],
                "trainer_basis": "party"}

    def _one_trainer(self, foes) -> dict:
        try:
            hits = match_trainers(foes, self.extracted.get("trainers") or [])
        except Exception:  # noqa: BLE001 - an unread party or no trainer data: the intro text may still name it
            return {}
        names = {" ".join(x for x in (t.get("class_name"), t.get("name")) if x) for t in hits}
        if len(names) != 1 or "" in names:
            return {}
        # rematch rows share the name: the id only when one row matched
        return {"trainer": names.pop(), "trainer_id": hits[0].get("id") if len(hits) == 1 else None,
                "trainer_basis": "party"}

    def _write_state(self, state, goal, last_id) -> None:
        if state is None:
            return
        nuz = None
        if self.engine is not None:
            try:
                nuz = {**self.engine.ledger.summary(), "over_cap": list(self._over_cap)}
            except Exception:  # noqa: BLE001
                nuz = None
        write_state(self.run.dir, snapshot_from(state, self.profile, self.tables, self.extracted, goal, last_id,
                                                nuzlocke=nuz, extra=self._lookup_blocks(state),
                                                rules=getattr(self.engine, "rules", None),
                                                ledger=self._ledger()))

    def _ledger(self):
        try:
            return self.engine.ledger if self.engine is not None else None
        except Exception:  # noqa: BLE001 - no evidence: the plain read, and the cap past the last badge is unknown
            return None

    def _lookup_blocks(self, state) -> dict:
        """state.json `bag`, `team` and `pc`: a block that cannot be read keeps its previous value, and nothing
        here ever reaches a tool result."""
        keep = self._blocks
        try:
            from pipeline import paths
            from pipeline.nuzlocke import lookups
            from pipeline.state.bag import read_bag
            from pipeline.state.storage import read_storage

            ex = self._lookup_ex
            if ex is None:
                ex = self._lookup_ex = lookups.Extracted(paths.rom_dir(self.run.rom_id) / "extracted")
            led = self.engine.ledger if self.engine is not None else None
            rules = self.engine.rules if self.engine is not None else None
        except Exception:  # noqa: BLE001
            return dict(keep)
        for key, make in (
            ("bag", lambda: lookups.bag_block(read_bag(self.client, self.profile, ex.items))),
            ("team", lambda: lookups.team_block(ex, state, led)),
            ("pc", lambda: lookups.pc_block(read_storage(self.client, self.profile, ex._load("species")), rules)),
        ):
            try:
                val = make()
                if val is not None:
                    keep[key] = val
            except Exception:  # noqa: BLE001 - keep the previous value
                pass
        return dict(keep)

    def _repair_names(self, after, ids) -> None:
        """A Pokémon named outside a logged `nickname` (in the PC, or a call that lost track of the keyboard): the party
        and box reads give the ledger's unnamed Pokémon their names. An unknown species name leaves the name unknown."""
        led = self.engine.ledger
        if not led.unnamed:
            return
        found = [("party", i, None, m) for i, m in enumerate(getattr(after, "party", None) or []) if hasattr(m, "personality")]
        try:
            from pipeline.state.storage import read_storage
            boxes = read_storage(self.client, self.profile, None)["boxes"]   # no species table: only names are read
            found += [("box", x["slot"], b["index"], x["mon"]) for b in boxes for x in b["mons"]]
        except Exception:  # noqa: BLE001 - an unreadable PC names nothing there
            pass
        for where, slot, box, m in found:
            k = led.key(m)
            if k is None or k not in led.unnamed or getattr(m, "is_egg", False):
                continue
            name = (getattr(m, "nickname", "") or "").strip()
            sp = str((self.engine.species.get(m.species) or {}).get("name") or "")
            # no species name: a default name (the species in capitals) cannot be told from a nickname
            if not sp or not name or name.casefold() == sp.casefold():
                continue
            dup = name.casefold() in {n.casefold() for n in led.nicknames if n}
            data = {"personality": m.personality, "species": m.species, "name": name, "where": where,
                    **({"party_slot": slot} if where == "party" else {"box": box, "box_slot": slot}),
                    "slots_from": 0, "source": "rules"}
            eid = self.emit("nickname", data, source="rules", state=after, ids=ids)
            led.apply({"id": eid, "type": "nickname", "data": data})
            if dup:      # typed by raw presses, past the uniqueness check: the true name is kept and noted
                note = {"note": "nickname_duplicate", "personality": m.personality, "name": name}
                eid = self.emit("rule_note", note, source="rules", state=after, ids=ids)
                led.apply({"id": eid, "type": "rule_note", "data": note})

    # -- public ---------------------------------------------------------------------------------
    def around(self, tool: str, args: dict, call) -> dict:
        if self.run is None:
            return {"status": "failed", "reason": "no_run", "hint": "no active run: start one with ./start.sh <rom-id> [run-id]; nothing was pressed"}
        self._open()
        ids: list[str] = []
        err = None
        before = self._read()
        gid = None
        logged = _from0(tool, args)    # the log's copy; the engine and the tool keep their own numbers
        try:
            gid = self._emit("goal_start", {"tool": tool, "args": logged}, before, ids=ids, kind="goal_start")
            if before is not None and not self._seeded_start:
                self._visited.add((before.map_group, before.map_num))
            self._seeded_start = True
            if args.get("reason"):
                self._decision(tool, logged, before, ids)
        except Exception as e:  # noqa: BLE001
            err = f"{type(e).__name__}: {e}"
        base = len(ids)
        self._items_lost = []
        refusal = None
        screen = getattr(before, "screen", None) if tool != "press_buttons" else None
        if screen in ("pokenav", "start_menu"):     # note 344: never driven
            refusal = POKENAV_OPEN if screen == "pokenav" else MENU_OPEN
        elif self.engine is not None:
            try:
                self.engine.exp_news = None
                self.engine.unchecked = {}      # a new call: a raised call's skipped-check notes are not this one's
                # a re-folded log's last battle that was never judged (a crash or an error in after) is judged first
                self.engine.judge_tail(before, lambda t, d, **k: self.emit(t, d, source="rules", ids=ids, **k))
                refusal = self.engine.check(tool, args, before,
                                            lambda t, d, **k: self.emit(t, d, source="rules", ids=ids, **k))
            except Exception as e:  # noqa: BLE001 - fail closed: rules that cannot be evaluated are not enforced by running
                err = f"{type(e).__name__}: {e}"
                refusal = f"rule_check_failed: the rules could not be checked ({err}); nothing was pressed"
        if refusal:
            return self._refuse(tool, logged, refusal, before, gid, ids, err)
        seg = {"before": before, "n": 0, "errs": []}     # the inner calls already logged (grind's), and where they ended

        def part(t, a, o, preview=None):
            if preview is not None:
                self.saw_preview(preview)
            now = self._read() or seg["before"]
            rb, e, _ = self._record(t, a, o, seg["before"], now, ids)
            seg["before"], seg["n"] = now, seg["n"] + len(o.get("new_events") or [])
            seg["errs"].append(e)
            return rb
        token = PART.set(part)
        trace = RouteTrace(tool, logged, gid) if tool in ROUTE_TOOLS else None
        route_token = TRACE.set(trace)
        try:
            out = call()
        except BaseException as e:
            try:
                end = {"tool": tool, "args": logged, "goal_start": gid,
                       "status": "error", "reason": f"{type(e).__name__}: {e}"}
                if trace is not None and (route := trace.result(None)):
                    end["route"] = route
                self._emit("goal_end", end, self._read() or before, ids=ids)
            except Exception:  # noqa: BLE001
                pass
            raise
        finally:
            TRACE.reset(route_token)
            PART.reset(token)
        after = self._read() or before
        rules_block = watchdog = None
        try:
            rest = out
            if seg["n"] and isinstance(out, dict) and isinstance(out.get("new_events"), list):
                rest = {**out, "new_events": out["new_events"][seg["n"]:]}
            rules_block, e, after = self._record(tool, args, rest, seg["before"], after, ids)
            err = "; ".join(filter(None, (err, *seg["errs"], e))) or None
            status = out.get("status") if isinstance(out, dict) else None
            if isinstance(out, dict) and "error" in out and status is None:
                status = "error"
            end = {"tool": tool, "args": logged, "goal_start": gid, "status": status,
                   "reason": out.get("reason") if isinstance(out, dict) else None,
                   "steps": out.get("steps") if isinstance(out, dict) else None}
            if trace is not None and (route := trace.result(out)):
                end["route"] = route
            if isinstance(out, dict) and "error" in out:
                end["error"] = out["error"]
            if isinstance(out, dict) and status not in ("done", None):
                end.update({k: out[k] for k in ("hint", "menu") if out.get(k)})   # why it stopped, and the screen read
            if isinstance(out, dict):    # what a walk learned about the surf bit (pipeline.exec.travel.SURF_KEYS)
                end.update({k: out[k] for k in ("surf_bit_confirmed", "surf_bit_unconfirmed", "surf_bit_unsaved",
                                                "surf_bit_contradiction") if out.get(k)})
            if self._no_progress(status, before, after, len(ids) == base) and self._drop_goal_save(gid):
                end["save_dropped"] = True
            self._moves_read(after, ids)
            last = self._emit("goal_end", end, after, ids=ids)
            watchdog = self._watchdog(after, ids)
            last = self._seen_id or last  # a watchdog event may follow goal_end
            self._write_state(after, {"tool": tool, "args": logged, "status": status}, last)
            self._write_cast()
        except Exception as e:  # noqa: BLE001
            err = _why(e)
        if isinstance(out, dict):
            out = dict(out)
            if ids:
                out["event_ids"] = ids
            if rules_block is not None:
                out["rules"] = rules_block
            if self._items_lost != []:      # None: not known yet
                out["held_items_lost"] = self._items_lost
            if watchdog:
                out["watchdog"] = watchdog
            if err:
                out["record_error"] = err
        return out

    def _record(self, tool, args, out, before, after, ids) -> tuple:
        """The events of one call (or one inner call of grind) and the rules' judgement of them: (rules block, error,
        the state after as the rules took it)."""
        err = rules_block = None
        self._collect = []
        try:
            self._derive(tool, args, out, before, after, ids)
        except Exception as e:  # noqa: BLE001 - the rules still judge the events already written (a logged loss)
            err = _why(e)
        finally:
            derived, self._collect = self._collect, None
        if self.engine is not None and isinstance(out, dict):
            try:
                # a battle that began mid-call may have been read before the enemy party was loaded;
                # _ensure_battle re-read the settled state, so hand the engine that one
                ls = self.last_state
                if (ls is not None and getattr(ls, "mode", None) == "battle" and getattr(ls, "enemy_party", None)
                        and not (after is not None and getattr(after, "enemy_party", None))):
                    after = ls
                rules_block = self.engine.after(
                    tool, args, out, before, after, derived,
                    lambda t, d, **k: self.emit(t, d, source="rules", ids=ids, **k))
                self._over_cap = list((rules_block or {}).get("over_cap") or [])
                if tool == "nickname" or tool in PC_TOOLS:
                    self._repair_names(after, ids)
            except Exception as e:  # noqa: BLE001
                err = "; ".join(filter(None, (err, _why(e))))
                self._stale = True  # the ledger may hold part of this call: re-fold it from the log next call
        return rules_block, err, after

    def _refuse(self, tool, args, refusal, before, gid, ids, err) -> dict:
        head, _, rest = refusal.partition(":")
        if head.strip() in ("run_over", "rule_blocked", "rule_check_failed", "cap_unknown", "encounter_at_risk",
                            "pokenav_open", "menu_open"):
            reason, hint = head.strip(), rest.strip()
        else:
            reason, hint = "rule_blocked", refusal
        status = "interrupted" if reason == "encounter_at_risk" else "failed"     # a warning to confirm past, not a refusal
        out = {"status": status, "reason": reason, "hint": hint}
        try:
            end = {"tool": tool, "args": args, "goal_start": gid, "status": status,
                   "reason": reason, "steps": None, "hint": hint}
            if self._drop_goal_save(gid):
                end["save_dropped"] = True
            last = self._emit("goal_end", end, before, ids=ids)
            out.update(self._watchdog_out(before, ids))
            last = self._seen_id or last
            self._write_state(before, {"tool": tool, "args": args, "status": status}, last)
        except Exception as e:  # noqa: BLE001
            err = _why(e)
        if ids:
            out["event_ids"] = ids
        if err:
            out["record_error"] = err
        return out

    def _watchdog_out(self, state, ids) -> dict:
        w = self._watchdog(state, ids)
        return {"watchdog": w} if w else {}

    def _drop_goal_save(self, gid) -> bool:
        drop = getattr(self.saves, "drop_goal", None)
        try:
            return bool(drop and drop(gid))
        except Exception:  # noqa: BLE001
            return False

    @staticmethod
    def _no_progress(status, before, after, quiet) -> bool:
        """A failed goal that changed nothing: same map/xy/mode/party and no events beyond goal_start/decision."""
        if status == "done" or not quiet or before is None or after is None:
            return False
        key = lambda s: (s.map_group, s.map_num, s.x, s.y, s.mode, _party_ids(s))  # noqa: E731
        return key(before) == key(after)

    def saw_preview(self, pv) -> None:
        """A battle_preview result (that tool is not recorded): the prediction a KO before any done/turn reads."""
        if isinstance(pv, dict) and "error" not in pv:
            self._preview = pv

    def narrate(self, text: str, mood: str | None = None, kind: str = "story", topic: str | None = None,
                rom: bool = False) -> dict:
        """A `narration` event: a story line, or a note (`kind="note"`, a `topic` key, at most 400 characters) that
        a fresh player reads back from the log; `rom=True` also puts a note on the area's page of the ROM's wiki."""
        if self.run is None:
            return {"status": "failed", "reason": "no_run", "hint": "no active run"}
        if kind not in ("story", "note") or (rom and kind != "note"):
            return {"status": "failed", "reason": "bad_kind",
                    "hint": "kind is story or note; only a note goes to the wiki (rom=True)"}
        if not str(text).strip() or (kind == "note" and len(text) > 400):
            return {"status": "failed", "reason": "bad_text",
                    "hint": f"text is not empty; a note is at most 400 characters (this one is {len(text)}); "
                            "a story has no limit"}
        if (kind == "note") != (topic is not None) or (topic is not None and not re.fullmatch(r"[a-z0-9-]{1,40}", topic)):
            return {"status": "failed", "reason": "bad_topic",
                    "hint": "a note needs a topic of a-z, 0-9 and '-' (at most 40 characters); a story has none"}
        self._open()
        try:
            st = self._read()
            data = {"text": text}
            if mood:
                data["mood"] = mood
            if kind == "note":       # a story carries no kind: old logs read as story
                data |= {"kind": "note", "topic": topic}
            eid = self._emit("narration", data, st, source="claude")
            self._write_state(st, None, eid)
            out = {"status": "done", "event_id": eid}
            if rom:
                out |= self._wiki_note(eid, text, topic)
            return out
        except Exception as e:  # noqa: BLE001
            return {"status": "failed", "reason": "record_error", "hint": f"{type(e).__name__}: {e}"}

    def _wiki_note(self, eid, text, topic) -> dict:
        """The wiki half of narrate(rom=True): the note is already in the log, so a failure here is only `wiki_error`."""
        from pipeline.run import ask

        test = ask.is_test_run(self)
        try:
            ev = next(e for e in reversed(self.log.tail(50)) if e["id"] == eid)
            key = f"{self.run.run_id}/{eid} [{topic}]" + (f" {ask.TEST_TAG}" if test else "")
            page, wrote = ask.append_wiki_line(self, ev, ask._one_line(text), key)
            if not wrote:
                return {"wiki": page, "wiki_skipped": "same note on the page"}
            return {"wiki": page} | ({"wiki_tagged": "test run"} if test else {})
        except Exception as e:  # noqa: BLE001
            return {"wiki_error": f"{type(e).__name__}: {e}"}

    # -- derivation -----------------------------------------------------------------------------
    def _decision(self, tool, args, before, ids) -> None:
        preview = self._preview if tool in BATTLE_TOOLS else None
        context = {"preview": preview} if preview else {"state": before.summary() if before else None}
        options = []
        mine = (preview or {}).get("mine") or []
        if isinstance(mine, dict):          # a double battle: {pos: rows}; the rows of the seats given an order
            acting = [o.get("pos") for o in (args.get("action") or {}).get("orders") or [] if isinstance(o, dict)]
            for pos, rows in mine.items():
                for m in rows if isinstance(rows, list) and (not acting or pos in acting) else []:
                    if isinstance(m, dict):
                        options.append({"label": f"{pos}: {m.get('move')}", "numbers": {
                            t: {k: v[k] for k in NUMBER_KEYS if k in v}
                            for t, v in (m.get("vs") or {}).items() if isinstance(v, dict)}})
            mine = []
        for m in mine:
            if isinstance(m, dict):
                options.append({"label": m.get("name") or m.get("move"),
                                "numbers": {k: m[k] for k in NUMBER_KEYS if k in m}})
        chosen = {k: v for k, v in args.items() if k != "reason"}
        self._emit("decision", {"kind": tool, "context": context, "options": options,
                                "chosen": chosen, "reason": args["reason"]}, before, source="claude", ids=ids)

    def _derive(self, tool, args, out, before, after, ids) -> None:
        if not isinstance(out, dict):
            return
        if tool == "press_buttons":
            operator = args.get("operator") is True
            manual = {"seq": args.get("seq"), "frame": out.get("frame")}
            if operator:
                manual.update(operator=True, reason=args.get("reason"))
            self._emit("manual_input", manual, after, source="user" if operator else "tracker", ids=ids)
        closed = self._close_unfinished_battle(out, before, after, ids)
        evs = [e for e in out.get("new_events") or [] if isinstance(e, dict)]
        ends = [i for i, e in enumerate(evs) if e.get("type") == "battle_end"]
        # the call began out of battle and ended battles in it: each one's start is written from its own events below
        own = bool(ends) and self._open_battle is None and getattr(before, "mode", None) != "battle"
        if before is not None and after is not None and \
                (before.map_group, before.map_num) != (after.map_group, after.map_num):
            key = (after.map_group, after.map_num)
            first = key not in self._visited
            self._visited.add(key)
            self._emit("map_enter", {"from": [before.map_group, before.map_num], "to": list(key),
                                     "first_visit": first, "name": self._map_name(*key)},
                       after, shot=first, ids=ids)
        self._progress_events(before, after, ids)
        call_open = None        # the lines of a call still on screen: the walk's stop hint quotes them again
        for call in out.get("phone_calls") or []:
            if (lines := _lines(call["text"])) and after is not None:
                at = copy.copy(after)       # where it rang: the walk went on from there
                (at.map_group, at.map_num), (at.x, at.y) = map(int, call["map"].split(".")), call["at"]
                self._emit("dialogue", {"lines": lines, "phone_call": True}, at, ids=ids)
                call_open = lines if call.get("open") else None
        lines = _said(tool, out)
        if tool in DIALOGUE_TOOLS and lines and lines != call_open and (tool not in WALK_TOOLS
                                              or out.get("reason") == "dialogue"):
            self._emit("dialogue", {"lines": lines}, after, ids=ids)
        # the battle just closed is over (its screen may still be fading): not a late start, unless a new one began
        fresh = closed and before.mode not in ("overworld", "dialogue") and self._new_foe(after, self._ended_foes)
        if not own and (not closed or fresh or (before.mode in ("overworld", "dialogue") and after.mode == "battle")):
            start = before
            if fresh:                      # the new battle's party has the catch, which the state before lacks
                start = copy.copy(before)
                start.party = after.party
            self._ensure_battle(tool, out, start, after, ids)
        bd = self._battle_data or {}
        if self._open_battle and bd.get("kind") == "trainer" and not bd.get("trainer") and (name := self._intro_name(out)):
            info = {"battle_start": self._open_battle, "trainer": name, "trainer_basis": "text"}
            if len(names := self._intro_names(out)) > 1:
                info["trainers"] = names            # a two-trainer battle: both, in the intro's order
            self._battle_data = {**bd, **info}
            self._emit("battle_info", info, after, ids=ids)
        if tool == "heal_at_center" and out.get("healed"):
            hp = out.get("party_hp") or {}
            self._emit("heal", {"where": "pokemon_center", "party_before": hp.get("before"),
                                "party_after": hp.get("after")}, after, ids=ids)
        if tool == "party_order" and out.get("reordered"):
            self._emit("party_reorder", _from0(tool, {"from": out.get("from"), "to": out.get("to"),
                                                      "personalities": out.get("personalities")}), after, ids=ids)
        logged = []    # items this call logged its own use event for (casefolded): the player's "used X!" is that use
        for key, tools in (("item_event", ("give_item", "take_item", "use_item", "use_repel", "battle_turn", "learn_move")),
                           ("item_events", ("battle_turn",)), ("grind_event", ("grind",)),
                           ("mart_event", ("buy", "sell")), ("nickname_event", ("nickname",)), ("pc_event", PC_TOOLS),
                           ("party_event", ("choose_party",))):
            got = out.get(key) if tool in tools else None
            # item_events: a double battle's items, one per order, each logged as a single battle's item_event is
            for raw in [got] if isinstance(got, dict) else [e for e in got if isinstance(e, dict)] if isinstance(got, list) else []:
                ev = dict(_from0(tool, raw))
                t = ev.pop("type", None)
                if isinstance(t, str) and t:
                    self._emit(t, ev, after, shot=key == "nickname_event", ids=ids)
                    if key in ("item_event", "item_events") and ev.get("item"):
                        logged.append(str(ev["item"]).casefold())
                else:  # a malformed actor event: note it and keep deriving the rest of the call
                    self._emit("record_error", {"tool": tool, "key": key, "event": ev,
                                                "why": "actor event without a type: not logged"}, after, ids=ids)
        hits = next((e["hits"] for e in out.get("new_events") or [] if e.get("type") == "hits"), [])
        # a failed call that drained hits (bridge_error) or read pages writes them here: they are not handed out again
        if tool in BATTLE_TOOLS and (out.get("status") in ("done", "interrupted") or hits or out.get("lines")):
            self._emit("turn", {"tool": tool, "action": args.get("action", {k: v for k, v in args.items() if k != "reason"}),
                                "preview": self._preview, "text": out.get("hint") or out.get("text"),
                                "status": out.get("status"), "reason": out.get("reason"), "active": out.get("active"),
                                "hits": hits}
                       | ({"actives": out["actives"]} if out.get("actives") else {})
                       | ({"retried": True} if out.get("retried") else {})
                       | ({"lines": out["lines"]} if out.get("lines") else {})
                       | ({"preview_after": self._full_summary(out)} if out.get("reason") == "turn"
                          and isinstance(out.get("state_summary"), dict) else {}), after, ids=ids)
        if tool == "catch" and isinstance(args.get("ball"), str):
            logged.append(args["ball"].casefold())   # the ball's throw is the catch's own record
        player = {"you", str(getattr(before or after, "player_name", "") or "").strip().casefold()} - {""}
        for i, ev in enumerate(evs):
            t = ev.get("type")
            if self._open_battle is None and t in IN_BATTLE:
                end = next((j for j in ends if j >= i), None)
                if end is not None:
                    self._start_from_events(tool, evs[i:end + 1], None if any(j < i for j in ends) else before,
                                            after, ids, last=end == ends[-1])
                elif getattr(after, "mode", None) == "battle":
                    self._ensure_battle(tool, out, before, after, ids)   # the battle the call ends in: the state's
            if t == "hits" and tool not in BATTLE_TOOLS:
                # grind: every turn's hits, each inside its battle (a battle tool's one turn is logged above)
                self._emit("turn", {"tool": tool, "action": {k: v for k, v in args.items() if k != "reason"},
                                    "preview": None, "text": None, "status": None, "reason": None, "active": None,
                                    "hits": ev.get("hits") or []}, after, ids=ids)
            elif t == "move_skipped":
                data = _from0(tool, {k: v for k, v in ev.items() if k != "type"})
                if data.get("personality") is None:     # the battle learn names no one: never guessed from the text
                    data["personality"] = None
                    data["unknown"] = [*dict.fromkeys([*data.get("unknown", []), "personality"])]
                self._emit(t, data, after, ids=ids)
            elif t == "battle_item":
                # whose use it is comes from the user the line names: the player's ("You" or the player's name) is ours
                ours = str(ev.get("user") or "").strip().casefold() in player
                if ours and (item := str(ev.get("item") or "").casefold()) in logged:
                    logged.remove(item)          # already logged by its own event (item_used, the catch)
                    continue
                sd = self._battle_data or {}
                partner = "partner" in (getattr(before, "battle_format", None), getattr(after, "battle_format", None))
                wild = sd.get("kind") == "wild"  # a wild Pokémon uses no items: no owner is invented
                # the player's name unread: a line naming someone else may still be ours
                side = "you" if ours else "unknown" if partner or wild or len(player) < 2 else "foe"
                self._emit("battle_item", {k: v for k, v in ev.items() if k != "type"}
                           | {"side": side, "battle_kind": sd.get("kind")}
                           | ({} if wild else {"trainer": sd.get("trainer")}), after, ids=ids)
            elif t in MOVE_EVENTS:
                data = _from0(tool, {k: v for k, v in ev.items() if k != "type"})
                if t == "evolution" and data.get("to_species") is None and data.get("decision") != "cancel":
                    mon = next((m for m in getattr(after, "party", None) or []
                                if data.get("personality") is not None and getattr(m, "personality", None) == data["personality"]), None)
                    if mon is not None:
                        data["to_species"] = mon.species  # branching evolution: read the result from the party
                if t == "evolution" and data.get("decision") != "cancel" and data.get("to_species") is not None:
                    data["to"] = self.tables.species(data["to_species"]).name  # name the species reached, never a stale guess
                # identity from RAM, not text: the one member whose species changed in this call
                evo = _evolved(before, after, getattr(self.engine, "shed", frozenset())) \
                    if data.get("personality") is None else None
                if evo and t == "evolution" and data.get("decision") != "cancel":
                    data["personality"], was, now = evo
                    data |= {"from": self.tables.species(was).name, "to_species": now,
                             "to": self.tables.species(now).name}
                elif evo and t == "move_learned" and data.get("mon") is None:
                    data["personality"] = evo[0]
                if data.get("personality") is None:
                    p = self._resolve(data.get("mon") or data.get("to"), after)
                    data["personality"] = p
                    if p is None:
                        data["unknown"] = ["personality"]
                if t == "evolution" and data.get("decision") != "cancel":
                    self._evos_logged.add((data.get("personality"), data.get("to_species")))
                self._emit(t, data, after, ids=ids,
                           **({"shot": True, "milestone": "evolution"} if t == "evolution" else {}))
            elif t in ("ko", "faint", "faint_unknown", "partner_faint"):
                self._emit(t, self._shot_data(args, ev, getattr(before, "party", None)), after, shot=True, milestone=t, ids=ids)
            elif t == "battle_end":
                self._ensure_battle(tool, out, before, after, ids, force=True)
                self._open_battle = None
                self._emit("battle_end", {k: v for k, v in ev.items() if k != "type"} | self._held_items_lost(after),
                           after, shot=True, ids=ids)
                self._preview = None
        if own and self._open_battle is None and getattr(after, "mode", None) == "battle":
            # the battle the call ends in (grind's shiny), unless the screen still shows a battle this call ended (a
            # learn prompt after the win): a foe the state shows that an ended battle had, or one an ended battle's
            # events could not name, starts nothing here (the next call writes it late if a battle is really on)
            foe = getattr((getattr(after, "enemy_party", None) or [None])[0], "personality", None)
            segs = [evs[(ends[k - 1] + 1 if k else 0):j + 1] for k, j in enumerate(ends)]
            known = [self._foes_of(sg) for sg in segs]
            if foe is not None and all(known) and not any(foe in f for f in known):
                self._ensure_battle(tool, out, before, after, ids)
        if tool in BATTLE_TOOLS and out.get("reason") == "turn" and isinstance(out.get("state_summary"), dict):
            self._preview = self._full_summary(out)
        if getattr(after, "mode", None) in ("overworld", "dialogue"):
            self._ended_foes = set()       # out of battle: a later battle with those foes is a new one
        # beside a partner the game rearranges the party itself: not a change of ours (plan's call)
        partner = "partner" in (getattr(before, "battle_format", None), getattr(after, "battle_format", None))
        if before is not None and after is not None and not partner:
            shed = getattr(self.engine, "shed", frozenset())
            # an evolution no tool logged (a scene played under press_buttons, or between calls): the party shows it,
            # the choice is unknown. Judged back on the field, from the last field state: by then the tools' own
            # evolution events are in, and an in-battle form change has reverted
            settled = getattr(after, "mode", None) in ("overworld", "dialogue")
            base, self._evo_base = self._evo_base or before, after if settled else self._evo_base or before
            for p, was, now in sorted(_species_changes(base, after, shed) if settled else ()):
                if now not in {e["target"] for e in self.tables.evolutions(was)}:
                    continue    # an in-battle form change (Mega, Castform, Aegislash, Zen Mode...) or its revert
                if (None, now) in self._evos_logged:
                    self._evos_logged -= {(None, now)}    # this one's own event, logged unnamed
                    self._evos_logged.add((p, now))
                elif (p, now) not in self._evos_logged:
                    self._evos_logged.add((p, now))
                    self._emit("evolution", {"decision": None, "from": self.tables.species(was).name,
                                             "to": self.tables.species(now).name, "to_species": now, "personality": p,
                                             "unknown": ["decision"]}, after, ids=ids, shot=True, milestone="evolution")
            b, a = _party_ids(before, shed), _party_ids(after, shed)
            if b != a:
                added = [p for p in a if p not in b]
                removed = [p for p in b if p not in a]
                self._emit("party_change", {"added": self._mons(after, added, shed),
                                            "removed": self._mons(before, removed, shed),
                                            "reordered": not added and not removed,
                                            "party": self._mons(after, a, shed)}, after, ids=ids)
                if tool not in PC_TOOLS:
                    self._boxed_by_game(before, after, removed, shed, evs, ids)

    def _boxed_by_game(self, before, after, removed, shed, evs, ids) -> None:
        """`pc_deposit` for a living member that left the party with no PC tool and is in a box now: the one a full party
        sends away for a catch (or a deposit by hand). Not found there, or the boxes unread: nothing is claimed. One that
        fell is not logged here: a game's own Nuzlocke mode boxes it, and the rules judge that death."""
        reader = getattr(self.engine, "pc_reader", None)
        fell = {e.get("personality") for e in evs if e.get("type") == "faint"}
        left = {m.personality: (i, m) for i, m in enumerate(before.party) if hasattr(m, "personality")
                and mon_key(m.personality, m.species, shed) in removed and m.hp > 0 and m.personality not in fell}
        if reader is None or not left:
            return
        try:
            boxes = reader()["boxes"]
        except Exception:  # noqa: BLE001 - boxes unread: the party_change stands alone
            return
        if not isinstance(boxes, list):     # NOT_DISCOVERED: this ROM's boxes are not known
            return
        for b in boxes:
            for x in b["mons"]:
                i, m = left.get(getattr(x["mon"], "personality", None), (None, None))
                if m is None or x["mon"].species != m.species or getattr(x["mon"], "hp", None) == 0:
                    continue
                self._emit("pc_deposit", {"personality": m.personality, "species": m.species, "nickname": m.nickname,
                                          "box": b["index"], "box_name": b["name"], "slot": x["slot"], "party_slot": i,
                                          "why": "the game stored it (no PC tool): a catch took its place, or by hand",
                                          "slots_from": 0}, after, ids=ids)

    def _progress_events(self, before, after, ids) -> None:
        """`flag_set` for story flags newly set across the call, and `badge` when no rules engine writes it (the engine
        owns badge events, with the new level cap). Nothing on a first read (no before) or an unreadable flag array."""
        if before is None or after is None:
            return
        bf, af = getattr(before, "flags", b"") or b"", getattr(after, "flags", b"") or b""
        if bf and len(bf) == len(af):
            new = [i * 8 + b for i, (x, y) in enumerate(zip(bf, af)) for b in range(8)
                   if y >> b & 1 and not x >> b & 1 and i * 8 + b >= TEMP_FLAGS]
            if new:
                self._emit("flag_set", {"flags": new}, after, ids=ids)
        bb, ab = getattr(before, "badges", None), getattr(after, "badges", None)
        if self.engine is None and bb is not None and ab is not None:
            for n in sorted(set(ab) - set(bb)):
                self._emit("badge", {"badge": n}, after, shot=True, milestone="badge", ids=ids)

    def _full_summary(self, out: dict) -> dict:
        """A turn result's state_summary with the full switch_ins rows the actor kept (every foe move's prediction):
        only when its compact rows are the very list the actor made for it, else the summary as it is."""
        s = out["state_summary"]
        try:
            pair = self.switch_ins_reader() if self.switch_ins_reader else None
        except Exception:  # noqa: BLE001 - no actor: the compact rows
            pair = None
        if pair and pair[1] is not None and s.get("switch_ins") is pair[0]:
            s = {k: v for k, v in s.items() if k != "switch_ins_full"} | {"switch_ins": pair[1]}
        return s

    def _shot_data(self, args, ev, party=None) -> dict:
        """Data of a ko/faint event: the actor's record plus the battle, the preview row for the move and the
        agent's own reason (args["reason"], not the tool's status reason). Rows are matched by battler identity
        (personality), never by name or position alone: `party` is the party as the call began (index = party slot,
        as `switch_ins` numbers it). A foe hit on ours reads `theirs` when the target was on the field in that
        preview, or the target's own `switch_ins` row when it was on the bench (it came in this turn); our hit reads
        `mine` when its attacker was on the field. No identified row: no prediction."""
        hit = ev.get("hit") or {}
        move = (hit.get("move") or "").casefold()
        pv = self._preview or {}
        ap, tp = hit.get("attacker_pos"), hit.get("target_pos")
        side = hit.get("side")
        foe = side == "foe"
        bench = pv.get("switch_ins")
        mons = list(party or [])

        def at(slot):
            m = mons[slot] if isinstance(slot, int) and 0 <= slot < len(mons) else None
            return getattr(m, "personality", None)
        rows_of = {at(s.get("slot")): s for s in bench or [] if isinstance(s, dict)} if isinstance(bench, list) else {}

        def on_field(p) -> bool:     # ours, and no bench row of that preview is it (`switch_ins` has every bench member)
            return isinstance(bench, list) and p is not None and p not in rows_of and p in {at(i) for i in range(len(mons))}
        # shortcut: our attacker is ruled out only when that preview had it on the bench, and the foe a row of `mine`
        # is against is the one on the field at the preview (the preview names no foe identity): a foe sent in earlier
        # in the same turn is not told apart
        whom = ev.get("personality") if foe else ((ev.get("attacker") or {}).get("personality"))
        inc = rows_of.get(whom) if foe and whom is not None else None
        rows = (inc.get("theirs") if inc else pv.get("theirs") if on_field(whom) else None) if foe \
            else pv.get("mine") if side == "you" and (whom is None or whom not in rows_of) else None
        dbl = isinstance(rows, dict)        # a double battle: the attacking seat's rows, then the numbers on the target
        rows = (rows.get(ap) or []) if dbl else rows or []
        row = next((r for r in rows
                    if isinstance(r, dict) and move and str(r.get("name") or r.get("move") or "").casefold() == move), None)
        if dbl and row is not None and not inc:     # a switch_ins row is already against the incoming mon
            vs = row.get("vs") or {}
            row = vs.get(tp) if foe else vs.get(target_name(BATTLER[tp], BATTLER[ap])) \
                if tp in BATTLER and ap in BATTLER else None
        text = str(hit.get("text") or "").casefold()
        if ("hurt by" in text or LANDED_RE.match(text)) and " used " not in text:
            row = None        # binding damage, a Future Sight landing: the move's row predicts its own use, not this
        sd = self._battle_data or {}
        out = {**{k: v for k, v in ev.items() if k != "type"}, "battle_kind": sd.get("kind"),
               "trainer": sd.get("trainer"), "prediction": row, "reason": args.get("reason")}
        if sd.get("kind") == "trainer" and sd.get("trainer") is None:  # the intro text was not read
            out["unknown"] = [*out.get("unknown", []), "trainer"]
        return out

    def _close_unfinished_battle(self, out, before, after, ids) -> bool:
        """A battle_start is open but the game is out of battle (or a new battle began from the overworld): no call
        saw its end (it ended between calls, or inside a call that returned not_my_turn). Write the battle_end now,
        late, with the outcome the log can show; the rules engine closes the encounter from it."""
        if self._open_battle is None or before is None or after is None:
            return False
        field = ("overworld", "dialogue")
        ended = any(isinstance(e, dict) and e.get("type") == "battle_end" for e in out.get("new_events") or [])
        # a call that began inside the open battle ends it with its own battle_end; one that began out of battle
        # (grind) ended later battles only: theirs never close this one
        if ended and before.mode not in field:
            return False
        if out.get("status") == "interrupted" and out.get("reason") == "evolution":
            return False   # the actor holds the scene after a catch: the call that decides it writes the battle_end
        bd = self._battle_data or {}
        known = {m.get("personality") for m in bd.get("party") or []}
        # beside a partner (owner's ruling): all of ours fainted is no loss (the loss text is), and the party the game
        # restores is no catch
        partner = bd.get("format") == "partner"
        # the ball worked and the naming call is done: the battle is over, though its screen may still be fading out
        # (tides-04 e000976). Not done, or named with no `where` (the game still asks where it goes): it goes on. A
        # catch only seen in the party ends nothing: the box message may still show, and the actor ends it after that
        named = out.get("nickname_event")
        gained = self._ball_caught and not partner and out.get("status") == "done" \
            and isinstance(named, dict) and named.get("where") is not None
        fresh = self._ball_caught and self._new_foe(after, self._start_foes)     # the next battle is on already
        if not (gained or fresh or after.mode in field or (before.mode in field and after.mode == "battle")):
            return False
        # out of battle when the call began: the battle ended before it, so a mon gained during the call is no catch
        end = before if before.mode in field else after
        party = _mons(end)
        # the text buffer is this battle's only when the call played no other battle (grind, or a new one began)
        text = "" if before.mode in field and (ended or after.mode == "battle") else self._last_text().lower()
        # an unreadable slot (now, or at the start) may be alive or be the "new" mon: lost/caught need the whole party
        whole = party_whole(end) and not bd.get("party_unreadable")
        # a game with its own Nuzlocke mode boxes the fallen as the battle ends, and after a loss puts another in the party
        gone = known - {m.personality for m in party}
        none_left = bool(gone) and not any(
            m.personality in known and m.hp > 0 and not getattr(m, "is_egg", False) for m in party)
        emptied = none_left and self.engine is not None and gone <= {m.personality for m in self.engine.boxed_fallen()} | {k & (SHED_BIT - 1) for k in self.engine.ledger.dead}
        if not partner and whole and (emptied or (party and all(m.hp <= 0 for m in party))):
            outcome = "lost"
        elif not partner and whole and not none_left and any(m.personality not in known for m in party) and known:
            outcome = "caught"
        elif self._ball_caught:
            outcome = "caught"   # the ball worked: a full party sends it to the PC, so no new party member shows it
        elif self.texts.any(LOST, text):
            outcome = "lost"
        elif not partner and whole and none_left:
            outcome = None       # the boxes do not show them fallen (or are unread): the new one is no proof of a catch
        elif self.texts.match("got_away", text):
            outcome = "ran"
        elif self._kos and (bd.get("kind") == "wild" or (bd.get("opponent") and self._kos >= len(bd["opponent"]))
                            or self.texts.any(WON, text)):
            outcome = "won"      # a trainer's side needs all its Pokémon down (or the win text): one ko may precede an unseen white-out
        else:
            outcome = None
        # late: this call did not end it (it was over already, or the call failed); one this call ended (the naming
        # keyboard or the nickname prompt closing a catch) is on time
        late = end is before or out.get("status") == "failed"
        data = {"outcome": outcome or "unknown", **({"late": True} if late else {})}
        if outcome:
            data["reason"] = {"won": "battle_won", "lost": "battle_lost", "caught": "caught", "ran": "ran"}[outcome]
        else:
            data["unknown"] = ["outcome"]
        self._open_battle = None
        self._preview = None
        self._emit("battle_end", data | self._held_items_lost(end), after, shot=True, ids=ids)
        return True

    def _held_items_lost(self, end) -> dict:
        """{"held_items_lost": [...]} for each party member that ended the battle without the item it began with (knocked
        off, eaten, thrown, swapped); {} when none did. The game gives most lost items back as the battle ends, never a
        berry: `end`, the state after it, already shows that. An older log's battle_start has no items: nothing is said.
        A catch closed by its naming can still be on the battle screen, before the game gives back: then unknown."""
        try:
            began = {m.get("personality"): m["held_item"] for m in (self._battle_data or {}).get("party") or [] if m.get("held_item")}
            name = lambda i: self.tables.item(i).name if i else None  # noqa: E731
            lost = [{"slot": i, "name": m.nickname, "began_with": name(began[m.personality]), "holds_now": name(m.held_item)}
                    for i, m in enumerate(getattr(end, "party", None) or [])
                    if getattr(m, "personality", None) in began and m.held_item != began[m.personality]]
        except Exception:  # noqa: BLE001 - an unread item never loses the battle_end
            return {}
        if lost and getattr(end, "mode", None) not in ("overworld", "dialogue"):
            self._items_lost = None
            return {"held_items_lost": None}
        self._items_lost = (self._items_lost or []) + lost
        return {"held_items_lost": lost} if lost else {}

    @staticmethod
    def _new_foe(after, foes: set) -> bool:
        """`after` is in a battle whose foe is none of `foes` (a closed or caught battle's); False when either is unread."""
        foe = getattr((getattr(after, "enemy_party", None) or [None])[0], "personality", None)
        return getattr(after, "mode", None) == "battle" and bool(foes) and foe is not None and foe not in foes

    def _last_text(self) -> str:
        """The battle text buffer, which still holds the last page after the battle ("Got away safely!")."""
        try:
            return str(getattr(self._screen(self.client, self.profile), "text", "") or "")
        except Exception:  # noqa: BLE001
            return ""

    def _battle_visible(self, tool, out, before, after) -> bool:
        if after is not None and after.mode == "battle":
            return True
        if tool not in BATTLE_TOOLS and out.get("reason") == "battle":
            return True
        if _lines(out.get("text") or out.get("hint")) and any(
                ln.startswith(BATTLE_HINT_PREFIX) for ln in _lines(out.get("text") or out.get("hint"))):
            return True
        if before is not None and before.mode == "battle":
            return True
        # transitional: ask the screen (`menu_open`: the tool read a field menu it left open, so there is no battle)
        if (after is None or after.mode in (None, "unknown")) and not out.get("menu_open"):
            tries, delay = self.TRANSITION_POLL
            for i in range(tries):
                try:
                    if self._screen(self.client, self.profile).mode == "battle":
                        return True
                except Exception:  # noqa: BLE001
                    return False
                if i + 1 < tries:
                    try:
                        self.client.advance(delay)
                    except Exception:  # noqa: BLE001 - fakes / a stopped emulator: poll without advancing
                        pass
        return False

    def _ensure_battle(self, tool, out, before, after, ids, force=False) -> None:
        """Write battle_start once per battle: as soon as any call shows one, or late if a battle_end needs it."""
        if self._open_battle is not None:
            return
        if not force and not self._battle_visible(tool, out, before, after):
            return
        began = (before is None or before.mode != "battle") and (
            (after is not None and after.mode == "battle") or (tool not in BATTLE_TOOLS and out.get("reason") == "battle"))
        late = force or (not began and before is not None and before.mode == "battle")
        # the screen still shows the battle that just closed (a grind's last win, then its learn prompt): its end is in
        # the log, so the call that answers the prompt starts no battle
        foe = getattr((getattr(before, "enemy_party", None) or [None])[0], "personality", None)
        if late and not force and foe is not None and foe in self._ended_foes:
            new = getattr((getattr(after, "enemy_party", None) or [None])[0], "personality", None) \
                if getattr(after, "mode", None) == "battle" else None
            if new is None or new in self._ended_foes:
                return
            late = False        # the closed battle's screen, then a new foe: a battle this call began
        # a battle this call ended: the state before is its own (after it may show a later one's foe)
        mine = before is not None and before.mode == "battle" and bool(before.enemy_party) and any(
            isinstance(e, dict) and e.get("type") == "battle_end" for e in out.get("new_events") or [])
        src = before if mine else after if (after is not None and after.enemy_party) else before
        enemy = [{"species": m.species, "level": m.level, "personality": getattr(m, "personality", None)}
                 for m in (getattr(src, "enemy_party", None) or [])
                 if hasattr(m, "species")]
        party = [{"personality": getattr(m, "personality", None), "species": m.species, "level": m.level, "hp": m.hp, "max_hp": m.max_hp,
                  "held_item": getattr(m, "held_item", None)}
                 for m in (before.party if before is not None else []) if hasattr(m, "species")]
        if after is not None and after.mode != "battle" and not force and not mine:
            after = self._read() or after  # the transition has settled: take the enemy party from now
            src = after if after.enemy_party else src
            enemy = [{"species": m.species, "level": m.level, "personality": getattr(m, "personality", None)}
                 for m in (getattr(src, "enemy_party", None) or [])
                     if hasattr(m, "species")] or enemy
        bkind, trainer = self._battle_kind(out)
        named = self._trainer_by_party(getattr(src, "enemy_party", None)) if bkind == "trainer" else {}
        data = {"kind": bkind, "opponent": enemy, "party": party}
        fmt = next((f for s in (after, before) if (f := getattr(s, "battle_format", None)) in ("double", "partner")),
                   None)
        if fmt:                             # absent in a single battle (spec issue 1)
            data["format"] = fmt
        if before is not None and not party_whole(before):
            data["party_unreadable"] = True
        if named:
            data |= named
            if "trainer_id" in named and named["trainer_id"] is None:
                data["unknown"] = ["trainer_id"]
        elif trainer:
            data |= {"trainer": trainer, "trainer_basis": "text"}
            if len(names := self._intro_names(out)) > 1:
                data["trainers"] = names
        if late:
            data["late"] = True
        if tool == "grind" and not late:
            data["began_in"] = "grind"     # the actor played it inside the grind call: its next call is no new battle
        self._battle_data = data
        self._open_battle = self._emit("battle_start", data, after, shot=True, ids=ids,
                                       kind="battle_start", battle_kind=bkind)

    @staticmethod
    def _foes_of(seg) -> dict:
        """{personality: opponent row} of the foes a battle's own events name: a ko's target, a foe hit's attacker."""
        foes = {}
        for e in seg:
            f = e.get("target") if e.get("type") == "ko" else e.get("attacker") \
                if e.get("type") == "faint" and (e.get("hit") or {}).get("side") == "foe" else None
            if isinstance(f, dict) and f.get("species_id") is not None:
                foes.setdefault(f.get("personality", len(foes)), {
                    "species": f["species_id"], "level": f.get("level"), "personality": f.get("personality")})
        return foes

    def _start_from_events(self, tool, seg, before, after, ids, last=False) -> None:
        """battle_start of a battle that began and ended inside this call (grind plays several): its foe from its own
        ko and faint events, never from the state after the call (a later battle's); unknown when they name none.
        `before`: the state the call began in when this is its first battle (its party), else None. `last`: the call's
        last battle, whose kind gBattleTypeFlags still holds when the call ends out of battle."""
        foes = self._foes_of(seg)
        party = [{"personality": getattr(m, "personality", None), "species": m.species, "level": m.level, "hp": m.hp,
                  "max_hp": m.max_hp, "held_item": getattr(m, "held_item", None)} for m in (before.party if before is not None else []) if hasattr(m, "species")]
        # grind ends wild battles only (a trainer stops it at its start); only a wild battle is caught, run from or
        # fled; else the kind is said unknown (such a battle gets no encounter: the live kind is a later battle's)
        wild = tool == "grind" or any(e.get("type") == "battle_end" and e.get("outcome") in ("caught", "ran", "foe_fled")
                                      for e in seg)
        kind = "wild" if wild else None
        if kind is None and last and getattr(after, "mode", None) in ("overworld", "dialogue"):
            try:
                kind = self._live_battle_kind()
            except Exception:  # noqa: BLE001 - unreadable: unknown
                kind = None
        data = {"kind": kind, "opponent": list(foes.values()), "party": party, "foe_from": "events"}
        if unknown := (["opponent"] if not foes else []) + (["party"] if not party else []) + ([] if kind else ["kind"]):
            data["unknown"] = unknown
        self._battle_data = data
        self._open_battle = self._emit("battle_start", data, after, shot=True, ids=ids,
                                       kind="battle_start", battle_kind=kind)

    @staticmethod
    def _mons(state, keys, shed=frozenset()) -> list[dict]:
        by = {mon_key(m.personality, m.species, shed): m for m in state.party if hasattr(m, "personality")}
        return [{"personality": by[k].personality, "species": by[k].species, "nickname": by[k].nickname,
                 "level": by[k].level} for k in keys if k in by]
