"""Battle conditions tracker (D-063/D-065): the state a good hack shows on an info screen, built for every ROM.

Sources, in order of trust, each item carries `source`:
  "ram"   `gBattleMons[].status2` (all bits, decoded by `decode_volatile`), applied by `apply_ram`.
          RAM beats text: a RAM-owned item the RAM no longer shows is dropped.
  "text"  every start / end / count line of the battle text (`condition_phrases`), with the Gen 9
          durations. Counts the tracker keeps itself are flagged approximate where an item or ability
          can change them. Discovered RAM homes (gStatuses3 ...) plug in later through the discovery
          queue (`condition_discovery`).
The tracker wraps Task 7's FieldTracker (weather, terrain, screens, Trick Room); `feed` forwards every line
to it, `end_turn` advances both, and `export()` merges everything into one `Conditions`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from dataclasses import field as dfield

from pipeline.battle import condition_phrases as cph
from pipeline.battle.field import FieldTracker, line_side, normalize, turns_left
from pipeline.rom.layout import load_layout
from pipeline.rom.tables import from_layout

SIDES = ("you", "foe")
COUNTED = {"spikes", "toxic_spikes", "perish"}
FOE_PREFIXES = ("foe ", "wild ", "the wild ", "the foe", "the opposing ", "opposing ", "enemy ")
YOU_PREFIXES = ("ally ", "your ")


def _starts(t: str, name: str) -> bool:
    return bool(name) and t.startswith(name) and not t[len(name):len(name) + 1].isalnum()


def prefix_side(who: str, ours, foes, line: bool = False) -> str | None:
    """The side of a battler name (`line`: of a text line that starts with one) that carries a foe prefix (None: it carries
    none). "you" when one of `ours` only reads like a prefix ("The Wild", "Wild Crab"): the longest name that fits
    wins; "unknown" when a prefixed foe of `foes` fits as well. Names normalised."""
    t = normalize(who)
    if not (t + " ").startswith(FOE_PREFIXES):
        return None
    mine = max((len(n) for n in ours if (_starts(t, n) if line else t == n)), default=0)
    if not mine:
        return "foe"
    if line and not any(foes):        # the foe's name is not known: "the wild ..." may be either
        return "unknown"
    theirs = max((len(n) for p in FOE_PREFIXES for f in foes if f and _starts(t, n := f"{p.strip()} {f}")), default=0)
    return "you" if mine > theirs else "foe" if theirs > mine else "unknown"


TARGET_MISS_RE = re.compile(r"(?:^|[.!?…] )([^.!?…]+?) (?:avoided the attack|protected itself|is unaffected)")
OWN_MISS_RE = re.compile(r"(?:^|[.!?…] )([^.!?…]+?)'s attack missed")
MAX_LAYERS = {"spikes": 3, "toxic_spikes": 2}

# status2-backed names: the RAM is authoritative for these (see `apply_ram`).
RAM_OWNED = {"confusion", "infatuation", "torment", "uproar", "bide", "bound", "powder", "defense_curl",
             "transformed", "recharging", "rage", "substitute", "destiny_bond", "cant_escape", "nightmare",
             "curse", "foresight", "dragon_cheer", "focus_energy", "thrashing"}
# decode_volatile key -> (tracker name, counter key or None)
RAM_MAP = {"confusion_turns": ("confusion", True), "infatuated": ("infatuation", False),
           "torment": ("torment", False), "uproar_turns": ("uproar", True), "bide_turns": ("bide", True),
           "lock_confuse_turns": ("thrashing", True), "wrapped": ("bound", False),
           "powder": ("powder", False), "defense_curl": ("defense_curl", False),
           "transformed": ("transformed", False), "recharge": ("recharging", False),
           "rage": ("rage", False), "substitute": ("substitute", False),
           "destiny_bond": ("destiny_bond", False), "cant_escape": ("cant_escape", False),
           "nightmare": ("nightmare", False), "cursed": ("curse", False),
           "foresight": ("foresight", False), "dragon_cheer": ("dragon_cheer", False),
           "focus_energy": ("focus_energy", False)}
# Start phrases whose RAM home (gStatuses3, gDisableStructs, gSideStatuses, gFieldStatuses ...) is not read
# yet; each is a discovery candidate (condition_discovery). 1.15.2 on, the BattlePokemon volatiles carry every one of
# them (state.VOLATILES_FIELDS): `apply_ram` reads each the decoded volatile dict has, as it reads status2.
DISCOVERABLE_VOL = {"leech_seed", "taunt", "encore", "disable", "drowsy", "perish", "heal_block", "embargo",
                    "magnet_rise", "telekinesis", "charge", "laser_focus", "ingrain", "aqua_ring",
                    "gastro_acid", "smack_down", "imprison", "salt_cure", "syrup_bomb", "octolock",
                    "throat_chop", "power_trick", "tar_shot", "no_retreat", "miracle_eye", "minimize"}

RESTORE_NOTE = ("the server restarted mid-battle and the log misses some of the battle's text: weather, terrain, "
                "screens, hazards and volatiles from before the restart may be missing (unknown, not absent)")

MOVE_RE = re.compile(r"^(.*?) used (.+?)!")
DISABLE_RE = re.compile(r"'s (.+?) was disabled!")
PERISH_RE = re.compile(r"perish count fell to (\d)")


@dataclass
class Entry:
    count: int = 1                 # layers (Spikes), perish count
    turns: int | None = None       # turns left, decremented by `end_turn` unless `autodec` is off
    lasts: str | None = None       # display when the length is not fixed ("4-5")
    approx: bool = False           # an item/ability could change the duration
    source: str = "text"
    move: str | None = None        # Encore / Disable target move
    hp: int | None = None          # Substitute HP at creation (damage taken is not shown by the text)
    autodec: bool = True
    state: str | None = None       # semi_invulnerable: "underground" | "air" | "underwater" | "vanished"
    by: str | None = None          # future_sight: the name of the Pokemon that used it, normalized

    def compact(self, name: str):
        extra = {}
        if self.move:
            extra["move"] = self.move
        if self.hp is not None:
            extra["hp_at_start"] = self.hp
        if self.state:
            extra["state"] = self.state
        if self.by:
            extra["by"] = self.by
        left = None
        if self.turns is not None:
            left = f"≈{self.turns}" if self.approx else self.turns
        elif self.lasts:
            left = f"≈{self.lasts}"
        if extra:
            return {**({"turns": left} if left is not None else {}), **extra}
        if name in COUNTED:
            return self.count
        if left is None and self.approx and name.endswith("_turns"):     # weather_turns, terrain_turns
            return "unknown"
        return left if left is not None else True


@dataclass
class Conditions:
    """What the battle looks like beyond the HP bars. Built by `ConditionsTracker.export`."""
    turn: int = 1
    vol: dict = dfield(default_factory=lambda: {s: {} for s in SIDES})
    side: dict = dfield(default_factory=lambda: {s: {} for s in SIDES})
    field: dict = dfield(default_factory=dict)
    last_move: dict = dfield(default_factory=lambda: {s: None for s in SIDES})
    first_move: dict = dfield(default_factory=lambda: {s: None for s in SIDES})
    # (move, landed uses in a row) per side, ("", 0) before any move; None = unknown (no tracker or missing text)
    streak: dict = dfield(default_factory=lambda: {s: None for s in SIDES})
    # why a side's chains are unknown (None = they are known): the preview names it next to the assumed top step
    streak_why: dict = dfield(default_factory=lambda: {s: None for s in SIDES})
    # (side, battler name as the text prints it, no prefix) -> streak: a double battle's per-battler chains
    by_name: dict = dfield(default_factory=dict)
    # (side, normalized name) seen on both seats of a side this battle: its chain stays unknown to the battle end
    twins: set = dfield(default_factory=set)
    # (turn, used a move: True / loafed: False, firm) of the side's last tracked action since it came in; None = none.
    # firm: that turn and the current one are plain (no lock, no skipped menu), so its turn number is the game's
    acted: dict = dfield(default_factory=lambda: {s: None for s in SIDES})
    # the turn the side came in (0 at the battle start), so its first turn is came_in + 1; None = unknown (no tracker,
    # or a restart with no log)
    came_in: dict = dfield(default_factory=lambda: {s: None for s in SIDES})
    weather: str | None = None
    terrain: str | None = None
    trick_room: bool | None = None
    notes: list = dfield(default_factory=list)
    # Truant's phase phrases ("loaf", "recharge") this ROM's battle strings do not confirm (phrase_check false)
    unconfirmed: list = dfield(default_factory=list)
    hits: dict | None = None       # HitMemory.export() of the hit tracker (set by the actor); None = no memory

    def has(self, side: str, name: str) -> bool:
        return name in self.vol[side]

    def get(self, side: str, name: str) -> Entry | None:
        return self.vol[side].get(name)

    def hazards(self, side: str) -> dict:
        return {n: e.count for n, e in self.side[side].items() if n in HAZARD_NAMES}

    def compact(self, choice_lock: dict | None = None) -> dict:
        """Only the active conditions, e.g. {"you": {"volatiles": {"taunt": 2}, "side": {"spikes": 2}}, ...}."""
        out: dict = {}
        for s in SIDES:
            d = {}
            if self.vol[s]:
                d["volatiles"] = {n: e.compact(n) for n, e in sorted(self.vol[s].items())}
            if self.side[s]:
                d["side"] = {n: e.compact(n) for n, e in sorted(self.side[s].items())}
            out[s] = d
        if self.field:
            out["field"] = {n: e.compact(n) for n, e in sorted(self.field.items())}
        out["turn"] = self.turn
        lm = {s: m for s, m in self.last_move.items() if m}
        if lm:
            out["last_move"] = lm
        if choice_lock:
            out["choice_lock"] = dict(choice_lock)
        if self.notes:
            out["notes"] = list(self.notes)
        return out


# volatiles under which a side skips its action menu or is locked into its move: the turn count can drift from the game's
TURN_LOCKS = {"recharging", "thrashing", "bide", "uproar", "semi_invulnerable"}
# locks whose length differs by generation (Gen 3 Encore 3-6 turns, Disable 2-5 turns) and whose end the game prints:
# kept past the countdown (as "≈1") until that end line, a switch or a faint (live note 352)
HELD_TO_END_LINE = {"encore", "disable"}
HAZARD_NAMES = {"spikes", "toxic_spikes", "stealth_rock", "sticky_web", "steelsurge"}


def _opp(side: str) -> str:
    return "foe" if side == "you" else "you"


class ConditionsTracker:
    def __init__(self, field_tracker: FieldTracker | None = None, ram_confirmed: bool = True,
                 phrase_check: dict | None = None) -> None:
        # battle_text.json's phrase_check; None (no file): every phrase counts as confirmed
        self.phrase_check = phrase_check or {}
        self.field = field_tracker if field_tracker is not None else FieldTracker(phrase_check)
        # False while the profile's status2 offset is only inferred: RAM may add, never delete text.
        self.ram_confirmed = ram_confirmed
        self.names: dict[str, str | None] = {"you": None, "foe": None}
        self.ours: set[str] = set()     # our party's nicknames (normalised), set by the actor
        self.max_hp: dict[str, int | None] = {"you": None, "foe": None}
        self.reset()

    def reset(self) -> None:
        self.turn = 1
        self.vol: dict[str, dict[str, Entry]] = {s: {} for s in SIDES}
        self.side: dict[str, dict[str, Entry]] = {s: {} for s in SIDES}
        self.fld: dict[str, Entry] = {}
        self.last_move: dict[str, str | None] = {s: None for s in SIDES}
        self.first_move: dict[str, str | None] = {s: None for s in SIDES}
        # None = unknown (a restart with no log to replay) until that side switches
        self.streak: dict[str, tuple[str, int] | None] = {s: ("", 0) for s in SIDES}
        self.streak_why: dict[str, str | None] = {s: None for s in SIDES}   # set with a None streak; kept all battle
        self.by_name: dict[tuple[str, str], tuple[str, int]] = {}
        self.twins: set[tuple[str, str]] = set()   # set by the actor from a doubles read (the text has no seats)
        self._mover_key: tuple[str, str] | None = None
        self.acted: dict[str, tuple[int, bool, bool] | None] = {s: None for s in SIDES}
        self.came_in: dict[str, int] = {s: 0 for s in SIDES}   # in before turn 1; a switch-in on turn T acts first on T+1
        self._odd = False                      # this turn was not plain (a lock, a recharge, two moves of one side)
        self._used: dict[str, int] = {s: 0 for s in SIDES}
        self._mover: str | None = None         # the side whose "used" line was the line before, which a miss line ends
        self.names = {"you": None, "foe": None}
        self.max_hp = {"you": None, "foe": None}
        self._disagree: dict[tuple, str] = {}
        self._confirmed_seen: set = set()
        self.start_events: list[dict] = []     # start lines whose RAM home is unknown (discovery hook)
        self.unmatched: list[str] = []
        self.restore_note: str | None = None   # RESTORE_NOTE after a replay of an incomplete log (BattleActor)
        self.field.reset()

    # -- identity ------------------------------------------------------------------------
    def set_names(self, you: str | None = None, foe: str | None = None) -> None:
        if you:
            self.names["you"] = normalize(you)
        if foe:
            self.names["foe"] = normalize(foe)

    def _prefix_side(self, t: str, line: bool = True) -> str | None:
        return prefix_side(t, self.ours | {self.names["you"] or ""}, {self.names["foe"]}, line)

    def _first_side(self, t: str, line: bool = True) -> str | None:
        """Side of the battler named at the start of a rendered line (None = not a known battler)."""
        if side := self._prefix_side(t, line):
            return None if side == "unknown" else side
        if t.startswith(YOU_PREFIXES):
            return "you"
        for s in SIDES:
            n = self.names[s]
            if n and t.startswith(n):
                return s
        if any(self.names.values()):
            return None
        return "you"       # Gen 3 text prefixes only the opponent

    # -- feeding -------------------------------------------------------------------------
    def feed(self, text: str) -> list[str]:
        """Apply one battle text line; returns the changes made (for logs and tests)."""
        t = normalize(text)
        changes: list[str] = []
        if not t:
            return changes
        had = self.field.weather
        changes += self.field.feed(text)
        w, wc = self.field.weather, self.field.counters["weather"]
        if w and w != had and wc and wc["elapsed"] == 0:      # a start line, not "already up"
            self.start_events.append({"name": f"weather_{w}", "side": None, "kind": "weather"})
        mover, self._mover = self._mover, None
        mkey, self._mover_key = self._mover_key, None
        self._feed_moves(t, changes)
        self._feed_miss(t, self._mover or mover, self._mover_key or mkey)   # a page may hold the "used" line and the miss
        self._feed_switches(t, changes)
        first = self._first_side(t)
        if first and cph.LOAF[0] in t:
            self.acted[first] = (self.turn, False, False)
        # a hack that words these differently leaves the turn unread: `unconfirmed` (phrase_check) makes the
        # preview assume the foe Truant acts
        if cph.RECHARGE[0] in t or any(n in self.vol[s] for s in SIDES for n in TURN_LOCKS):
            self._odd = True
        for p in cph.ALL:
            if p.match not in t or not all(a in t for a in p.also) or any(n in t for n in p.not_):
                continue
            ch = self._apply(p, t, first)
            if ch:
                changes.append(ch)
        m = DISABLE_RE.search(t)
        if m and first and "was disabled!" in t:
            if self._set_vol(first, "disable", Entry(turns=4, move=m.group(1).strip()), changes):
                pass
        m = PERISH_RE.search(t)
        if m and first:
            e = self.vol[first].setdefault("perish", Entry(source="text", autodec=False))
            e.count = int(m.group(1))
            e.source = "text"
            changes.append(f"{first} perish {e.count}")
        if "perish in three turns" in t or "faint in three turns" in t:
            for s in SIDES:
                self.vol[s]["perish"] = Entry(count=3, source="text", autodec=False)
            changes.append("both perish 3")
        if first and "fainted!" in t:
            self._switch(first, t)
            changes.append(f"{first} fainted")
        return changes

    def _feed_moves(self, t: str, changes: list[str]) -> None:
        m = MOVE_RE.match(t)
        if not m or " to get pumped" in t or "instructed" in t:
            return
        who = self._first_side(m.group(1) + " ", line=False)
        move = m.group(2).strip()
        if move:      # per battler, whoever it is (in doubles an ally's line has no prefix and no tracked name)
            key = _battler_key(m.group(1), self._prefix_side(m.group(1), line=False))
            prev, n = self.by_name.get(key, ("", 0))
            self.by_name[key] = (move, n + 1 if prev == move else 1)
            self._mover_key = key
        if who is None or not move:
            return
        self.last_move[who] = move
        self.acted[who] = (self.turn, True, False)
        self._used[who] += 1
        self._odd |= self._used[who] > 1      # a skipped menu folds two game turns into one tracked turn
        if self.streak[who] is not None:
            prev, n = self.streak[who]
            self.streak[who] = (move, n + 1 if prev == move else 1)
        self._mover = who
        if self.first_move[who] is None:
            self.first_move[who] = move
        self.vol[who].pop("semi_invulnerable", None)     # the landing turn prints its move line again
        mv = move.casefold()
        if mv != "destiny bond":
            self.vol[who].pop("destiny_bond", None)
        if mv in ("minimize", "defense curl", "dragon cheer"):
            self._set_vol(who, mv.replace(" ", "_"), Entry(), changes)

    def _feed_miss(self, t: str, mover: str | None, key: tuple[str, str] | None = None) -> None:
        # the lines hits.py reads as a miss or no effect, plus a failure, read only right after the mover's "used"
        # line (the game prints them there): each ends a growing chain (Rollout)
        # shortcut: English words, not the ROM's string table; a hack's own miss wording keeps the chain counting
        # up (shows more, never less); a matching line right after a "used" line that is not about that move
        # would end the chain early (shows less); read the battle strings if either misleads
        low = t.casefold()
        if not any(w in low for w in ("missed", "avoided", "protected itself", "doesn't affect", "unaffected",
                                      "had no effect", "but it failed")):
            return
        if m := OWN_MISS_RE.search(low):       # it names whose chain ends, also when that move's "used" line was not read
            mover = self._first_side(m.group(1) + " ", line=False) or mover
            key = _battler_key(m.group(1), self._prefix_side(m.group(1), line=False))
        elif not self.ram_confirmed and mover == "foe" and self._mover is None and ("but it failed" in low or (m := TARGET_MISS_RE.search(low)) and
                                                         self._first_side(m.group(1) + " ", line=False) == mover):
            return        # it can be of our move whose "used" line was not read: the foe's chain is never shown less
        if mover and self.streak[mover] is not None:
            self.streak[mover] = (self.streak[mover][0], 0)
        if key in self.by_name:
            self.by_name[key] = (self.by_name[key][0], 0)

    def _feed_switches(self, t: str, changes: list[str]) -> None:
        # one list of switch lines (condition_phrases, checked against the ROM); "in", not startswith: the real
        # line is "Your foe's weak! Get 'em, X!"; "^" anchors a match to the page start
        hit = {side for match, side, _ in cph.SWITCH_IN + cph.SWITCH_OUT
               if (t.startswith(match[1:]) if match.startswith("^") else match in t)}
        if cph.DRAGGED_IN[0] in t:      # only the opponent's name carries a prefix
            hit.add("foe" if self._prefix_side(t) == "foe" else "you")
        for side in ("foe", "you"):
            if side not in hit:
                continue
            self._switch(side, t)
            changes.append(f"{side} switch")

    def _switch(self, side: str, t: str = "") -> None:
        keep = {}
        if (self.last_move[side] or "").casefold() == "baton pass":
            keep = {n: e for n, e in self.vol[side].items() if n in cph.BATON_PASSABLE}
        self.vol[side] = keep
        self.last_move[side] = None
        self.first_move[side] = None
        self.streak[side] = ("", 0)
        # shortcut: a battler named on the switch or faint line starts over; one the line does not name (a hack's
        # wording) keeps its count, which shows more, never less
        self.by_name = {k: v for k, v in self.by_name.items() if not (k[0] == side and k[1] in t)}
        self.acted[side] = None
        self.came_in[side] = self.turn
        self._mover = None

    def _set_vol(self, side: str, name: str, e: Entry, changes: list[str]) -> bool:
        cur = self.vol[side].get(name)
        if cur is not None and cur.source.startswith("ram"):
            return False
        if cur is not None and e.turns is not None and cur.turns is not None:
            return False       # a repeated "is still active" line keeps the running count
        self.vol[side][name] = e
        changes.append(f"{side} {name}")
        if name in DISCOVERABLE_VOL and cur is None:
            self.start_events.append({"name": name, "side": side, "kind": "vol"})
        return True

    def _apply(self, p: cph.CP, t: str, first: str | None) -> str | None:
        k, name = p.kind, p.name
        if p.who == "line":
            who = line_side(t)
        elif p.who == "other":
            who = _opp(first) if first else None
        else:
            who = first
        if k == "vol_start":
            if who is None:
                return None
            if name == "focus_energy" and (self.last_move[who] or "").casefold() == "dragon cheer":
                name = "dragon_cheer"
            if name == "foresight" and (self.last_move[_opp(who)] or "").casefold() == "miracle eye":
                name = "miracle_eye"
            e = Entry(turns=p.turns, lasts=p.lasts, approx=p.approx)
            if name == "encore":
                e.move = self.last_move[who]
            if name == "substitute" and self.max_hp[who]:
                e.hp = max(1, self.max_hp[who] // 4)
            return f"{who} {name}" if self._set_vol(who, name, e, []) else None
        if k == "hidden":
            # shortcut: set from this line only; a tracker restarted mid-battle with no log to replay leaves it unset
            # (our rows then show the normal hit chance), and a turn the user cannot move (full paralysis) ends it in
            # the game with no move line, so it stays until that side's next move line; read STATUS3 if either bites
            if who is None:
                return None
            self.vol[who]["semi_invulnerable"] = Entry(move=self.last_move[who], state=name)
            return f"{who} {name}"
        if k == "vol_end":
            if who is None:
                return None
            return f"{who} {name} ended" if self.vol[who].pop(name, None) is not None else None
        if k == "side_start":
            if who is None:
                return None
            cur = self.side[who].get(name)
            if name in MAX_LAYERS:
                n = min(MAX_LAYERS[name], (cur.count if cur else 0) + 1)
                self.side[who][name] = Entry(count=n, source="text")
            elif cur is None:
                user = _opp(who)
                self.side[who][name] = Entry(turns=p.turns, source="text", **(
                    {"move": "Doom Desire" if "destiny" in p.match else "Future Sight", "by": self.names[user]}
                    if name == "future_sight" else {}))
            else:
                return None
            if cur is None:
                self.start_events.append({"name": name, "side": who, "kind": "side"})
            return f"{who} {name} {self.side[who][name].count}"
        if k == "side_end":
            if who is None:
                return None
            return f"{who} {name} ended" if self.side[who].pop(name, None) else None
        if k == "clear_hazard":
            if first is None:
                return None
            for s in (first, _opp(first)):
                if name in self.side[s]:
                    del self.side[s][name]
                    return f"{s} {name} cleared"
            return None
        if k == "field_start":
            if name in self.fld:
                return None
            self.fld[name] = Entry(turns=p.turns, source="text")
            self.start_events.append({"name": name, "side": None, "kind": "field"})
            return f"field {name}"
        if k == "field_end":
            return f"field {name} ended" if self.fld.pop(name, None) else None
        return None

    # -- the turn clock ------------------------------------------------------------------
    def end_turn(self) -> None:
        """One full turn passed (the action menu came back): count it down."""
        odd = self._odd or any(n in self.vol[s] for s in SIDES for n in TURN_LOCKS)
        self.acted = {s: a and (a if a[0] != self.turn else (a[0], a[1], not odd)) for s, a in self.acted.items()}
        self._odd, self._used = False, {s: 0 for s in SIDES}
        self.turn += 1
        self._mover = None
        self.field.end_turn()
        for group in (*self.vol.values(), *self.side.values(), self.fld):
            for name in [n for n, e in group.items() if e.turns is not None and e.autodec]:
                group[name].turns -= 1
                if group[name].turns <= 0 and name in HELD_TO_END_LINE and group is not self.fld:
                    group[name].turns, group[name].approx = 1, True
                elif group[name].turns <= 0:
                    del group[name]

    # -- RAM tier ------------------------------------------------------------------------
    def apply_ram(self, side: str, volatile: dict) -> None:
        """Merge decoded status2 for one battler. With a confirmed status2 offset RAM beats text for
        everything it covers (an owned item the RAM no longer shows is dropped). Unconfirmed: RAM only adds
        or updates (source "ram (unconfirmed)"), text entries are never deleted, and a disagreement is
        noted; a text-started item that the RAM also shows queues a `confirm_status2` event."""
        src = "ram" if self.ram_confirmed else "ram (unconfirmed)"
        have: set[str] = set()
        for key, (name, counter) in RAM_MAP.items():
            v = volatile.get(key)
            if not v:
                continue
            have.add(name)
            e = self.vol[side].get(name)
            if e is None:
                e = self.vol[side][name] = Entry()
            elif e.source == "text" and not self.ram_confirmed and (side, name) not in self._confirmed_seen:
                self._confirmed_seen.add((side, name))
                self.start_events.append({"name": name, "side": side, "kind": "confirm_status2"})
            e.source, e.autodec = src, False
            if counter:
                e.turns, e.approx, e.lasts = int(v), False, None
            self._disagree.pop((side, name), None)
        for name in DISCOVERABLE_VOL & volatile.keys():     # presence only: the text keeps its counts and moves
            if not volatile[name]:
                continue
            have.add(name)
            e = self.vol[side].get(name)
            if e is None:
                e = self.vol[side][name] = Entry(autodec=False)
                if name == "perish":           # the count the text last printed: one above the timer
                    e.count = int(volatile.get("perish_timer", 0)) + 1
            e.source = src
            self._disagree.pop((side, name), None)
        for name in list(self.vol[side]):
            if (name in RAM_OWNED or name in DISCOVERABLE_VOL and name in volatile) and name not in have:
                e = self.vol[side][name]
                if self.ram_confirmed or e.source.startswith("ram"):
                    del self.vol[side][name]
                else:
                    self._disagree[(side, name)] = (
                        f"status2 unconfirmed: RAM shows no {name.replace('_', ' ')} for {side}, text does")
        for k in [k for k in self._disagree if k[0] == side and k[1] not in self.vol[side]]:
            del self._disagree[k]

    def observe_state(self, st) -> None:
        """Names, max HP and the RAM tier from a freshly read `BattleState`."""
        self.set_names(you=getattr(st.player, "nickname", None) or st.player.name,
                       foe=getattr(st.foe, "nickname", None) or st.foe.name)
        self.max_hp = {"you": st.player.max_hp, "foe": st.foe.max_hp}
        self.apply_ram("you", st.player.volatile or {})
        self.apply_ram("foe", st.foe.volatile or {})

    # -- export --------------------------------------------------------------------------
    def export(self) -> Conditions:
        fe = self.field.export()
        c = Conditions(turn=self.turn, weather=fe["weather"], terrain=fe["terrain"],
                       trick_room=fe["trick_room"])
        c.last_move, c.first_move = dict(self.last_move), dict(self.first_move)
        if self.restore_note:      # a replay that misses text cannot count a chain
            c.streak_why = {s: "a restart replayed a battle log that misses some text" for s in SIDES}
        else:
            c.streak, c.streak_why, c.by_name = dict(self.streak), dict(self.streak_why), dict(self.by_name)
            c.twins = set(self.twins)
            now_odd = any(n in self.vol[s] for s in SIDES for n in TURN_LOCKS)
            c.acted = {s: a and (a[0], a[1], a[2] and not now_odd) for s, a in self.acted.items()}
            # a side's streak is None after a restart with no log: when it came in is unknown too
            c.came_in = {s: self.came_in[s] if self.streak[s] is not None else None for s in SIDES}
        c.notes = sorted(self._disagree.values()) + ([self.restore_note] if self.restore_note else [])
        c.unconfirmed = [n for n in ("loaf", "recharge") if self.phrase_check.get(n) is False]
        for s in SIDES:
            c.vol[s] = {n: Entry(**vars(e)) for n, e in self.vol[s].items()}
            c.side[s] = {n: Entry(**vars(e)) for n, e in self.side[s].items()}
            for n, cnt in fe["counters"]["side"][s].items():
                c.side[s][n] = _field_entry(cnt)
        c.field = {n: Entry(**vars(e)) for n, e in self.fld.items()}
        for key, ct in (("trick_room", fe["counters"]["trick_room"]),):
            if fe[key]:
                c.field[key] = _field_entry(ct or {})
        for key in ("weather", "terrain"):
            if fe[key] and fe["counters"][key]:
                c.field[f"{key}_turns"] = _field_entry(fe["counters"][key], up=None not in fe[f"{key}_may_be"])
        return c


def _field_entry(counter: dict, up: bool = False) -> Entry:
    """FieldTracker counter {"elapsed", "lasts"} -> Entry (exact turns left, or a range; 0 = it may be over; every length
    passed = unknown). `up`: it is known to be up, so at least 1 turn is left."""
    lasts, el = counter.get("lasts"), counter.get("elapsed")
    if lasts in (None, "unknown") or el is None:
        return Entry(approx=True, lasts=None if lasts in (None, "unknown") else lasts)
    if lasts == "permanent":
        return Entry()
    left = turns_left(counter)
    if not any(left):
        return Entry(approx=True, autodec=False)
    left = [max(n, int(up)) for n in left]
    if len(left) == 1:
        return Entry(turns=left[0], autodec=False)
    return Entry(lasts="-".join(map(str, left)), approx=True, autodec=False)


def _battler_key(who: str, side: str | None) -> tuple[str, str]:
    """(side, name) of a "used" line's battler text; `side`: its `prefix_side` (None: no foe prefix, ours)."""
    who, side = normalize(who), side or "you"
    for p in FOE_PREFIXES if side == "foe" else YOU_PREFIXES:
        if who.startswith(p):
            return side, who[len(p):].strip()
    return side, who


def battler_streak(c: Conditions, side: str, name: str | None, twin: bool) -> tuple[tuple[str, int] | None, str | None]:
    """(streak, why unknown) of one battler on `side` in a double battle, from the tracked text. `twin`: its ally
    has the same name, so the text cannot tell their chains apart."""
    if c.streak_why.get(side):
        return None, c.streak_why[side]
    if twin or (name and (side, normalize(name)) in c.twins):   # a twin's faint drops the shared chain mid-Rollout
        return None, "both battlers on that side share a name; the text cannot tell their chains apart"
    if not name:
        return None, "the battler's name was not read"
    return c.by_name.get((side, normalize(name)), ("", 0)), None


def conditions_from_state(state) -> Conditions:
    """The tracker-less fallback: only what `status2` shows (source "ram")."""
    t = ConditionsTracker()
    t.apply_ram("you", getattr(state.player, "volatile", None) or {})   # an empty seat in doubles is None
    t.apply_ram("foe", getattr(state.foe, "volatile", None) or {})
    c = t.export()
    c.streak = {s: None for s in SIDES}     # no battle text: a chain's length is unknown
    c.streak_why = {s: "no battle text was read" for s in SIDES}
    return c


def status2_confirmed(profile) -> bool:
    """False while the profile only infers the status2 offset ("inferred (zero at discovery)"). On an engine with its own
    layout file (1.15.2) an inferred offset stands when the fields found by value on both sides of the block (personality,
    otId) and the block itself are where the engine's struct has them."""
    sym = getattr(profile, "symbols", {}).get("gBattleMons")
    if from_layout(profile):
        lay, eng = (getattr(profile, "layouts", None) or {}).get("BattlePokemon") or {}, load_layout(profile).structs["battle_pokemon"]
        if all(lay.get(k) == eng[e] for k, e in (("personality", "personality"), ("status1", "status1"),
                                                 ("status2", "volatiles"), ("otId", "ot_id"))):
            return True
    return not any(str(e).startswith("inferred") and "status2" in str(e) for e in (sym.evidence if sym else []))
