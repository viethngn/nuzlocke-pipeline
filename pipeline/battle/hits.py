"""Per-hit records from battle text pages and RAM snapshots.

Text is the record of what happened; HP is best effort (spec M5d, "My calls after the builder check"). The tracker
only reads: `feed(text, snap)` once per new text page, `take_hits()` at the end of a call. A hit stays open while
its follow-up pages (crit, effectiveness, miss, "Hit N time(s)!", "fainted!") arrive and closes on the next move,
residual damage or `take_hits`; its damage is the target's HP at the hit's own page minus the last settled HP seen.
`snap` = {"you": {...}, "foe": {...}} (personality, species, nickname, level, hp, max_hp, status, stages, item,
ability); a missing value is None. A side or source the text does not make clear is "unknown"/"other", never a guess.
A residual (poison, weather, Leech Seed, Ingrain, Leftovers...) is its own record: its text is printed before the game
changes HP, so its page closes the hit before it. A heal's damage is negative. When a residual's own page already shows
its change, it and the move before it are split by its known amount (1/d of max HP) and marked "damage" (inferred).
`result` ("landed" | "failed") is on a move only when it is known: from the target's status or stage in RAM, or a page.
Leech Seed's sap (source "leech_seed") also writes the seeder seat's heal (source "leech_seed", "heal": true); an item's
heal names it (`item`); a binding move's damage each
turn is that move's (source "move", its user when seen); a move with no Pokémon target (its user, a field) hits no one,
but one that raised its user's HP (Roost, Recover, Rest: its user's HP between its "used" page and the next record) writes
that heal: source "move", target = its user, "heal": true, damage negative; its "regained health" page joins its text.
`FieldHitTracker` (hits_doubles.py) is this tracker with the format hooks (`_on_field`, `_seats`, `_begin`, `_close`,
`_faint`) for a field of positions.
"""

from __future__ import annotations

import re

from pipeline.battle import condition_phrases as cph
from pipeline.battle.conditions import MOVE_RE, YOU_PREFIXES, prefix_side
from pipeline.battle.field import normalize
from pipeline.battle.mechanics import EFFECT_MAP, _n, target_of
from pipeline.battle.seats import MOVE_TARGET
from pipeline.battle.texts import FALLBACK, HEALS, SELF_HEALS, Texts
from pipeline.rom.engine import load_engine_data
from pipeline.rom.tables import from_layout

SPLIT = re.compile(r"(?<=[!.…])\s+")
FAINT_RE = re.compile(r"^(.+?) fainted!")
HURT_RE = re.compile(r"^(.+?) (?:was|is) (?:hurt|damaged) by (.+?)[!.]|^(.+?) is (buffeted|pelted) by (.+?)[!.]"
                     r"|^(.+?) is hit with recoil")
SAPPED_RE = re.compile(r"^(.+?)'s health is sapped by ")
# who a miss page names: its user, or the target it did not hit
MISSED_RE = re.compile(r"^(.+?)'s attack missed|^(.+?) (?:avoided the attack|protected itself)", re.I)
# Future Sight / Doom Desire (hns src/battle_message.c:337, :338, :502): the page of its use, and of its hit two turns later
DELAY_RE = re.compile(r"foresaw an attack!|chose .+ as its destiny!", re.I)
LANDED_RE = re.compile(r"^(.+?) took the (.+) attack!")
MULTI_RE = re.compile(r"hit (\d+) time", re.I)
CONFUSED_RE = re.compile(r"^(.+?) is confused!")
ITEMS = ("life orb", "rocky helmet", "sticky barb", "black sludge", "jaboca", "rowap")
# A faint its user's own move caused (item 83), by the move's effect (expansion 1.9.3 src/data/moves_info.h:
# Self-Destruct, Explosion and Misty Explosion are EFFECT_EXPLOSION, Lunar Dance is EFFECT_HEALING_WISH, Steel Beam and
# Chloroblast EFFECT_MAX_HP_50_RECOIL, Struggle EFFECT_RECOIL_HP_25) or by text (src/battle_message.c): sText_PkmnCrashed
# "kept going and crashed!" (a missed High Jump Kick), sText_PkmnLaidCurse "cut its own HP and laid a CURSE" (a Ghost's
# Curse; Belly Drum's "cut its own HP and maximized" cannot faint), sText_PkmnHitWithRecoil "is hit with recoil!" (HURT_RE).
SELF_EFFECTS = {"EFFECT_EXPLOSION": "sacrifice", "EFFECT_MEMENTO": "sacrifice", "EFFECT_HEALING_WISH": "sacrifice",
                "EFFECT_FINAL_GAMBIT": "sacrifice", "EFFECT_MIND_BLOWN": "hp_cost", "EFFECT_MAX_HP_50_RECOIL": "hp_cost",
                "EFFECT_RECOIL_HP_25": "recoil"}
SELF_TEXT = (("kept going and crashed", "crash"), ("cut its own hp and laid a curse", "hp_cost"),
             ("cut its own hp and put a curse", "hp_cost"))
# A binding move (Wrap, Bind, Sand Tomb, Whirlpool, Infestation...) is EFFECT_HIT with this secondary MOVE_EFFECT
# (the engine's data file: 14 in expansion 1.9.3; every binding move's live preview row reads "100% effect 14"; 13 on
# 1.15.2, hns include/constants/battle.h:477: `wrap_id`, which the actor sets on its trackers)
MOVE_EFFECT_WRAP = load_engine_data("move_effect_ids")["ids"]["MOVE_EFFECT_WRAP"]


def wrap_id(profile) -> int:
    """MOVE_EFFECT_WRAP by the profile's engine data (1.15.2 on), else the module's (1.9.3, vanilla, no profile)."""
    return load_engine_data("move_effect_ids", profile)["ids"]["MOVE_EFFECT_WRAP"] if from_layout(profile) \
        else MOVE_EFFECT_WRAP
# Move targets with no Pokémon target (include/constants/battle.h, expansion 1.9.3, as seats.MOVE_TARGET; this ROM's
# profile.mechanics.move_targets reads Swords Dance 16, Spikes 64, Haze 272): its user (Bulk Up; screens and Tailwind
# are MOVE_TARGET_USER there too), the opponents' field (hazards), the whole field (weather, Trick Room)
# 1.15.2 on by name (mechanics.target_of): its user (USER_AND_ALLY: Howl raises the ally too), its foes' side, the field
NO_TARGET = {MOVE_TARGET["user"], MOVE_TARGET["opponents_field"], MOVE_TARGET["all_battlers"], 256,
             "TARGET_USER", "TARGET_USER_AND_ALLY", "TARGET_OPPONENTS_FIELD", "TARGET_FIELD", "TARGET_ALL_BATTLERS"}
# a status cured this turn (by its ability, or its own move) looks like one that never came
CURE_ABILITIES = {"shedskin", "hydration", "healer", "earlybird"}
CURE_EFFECTS = {"EFFECT_REFRESH", "EFFECT_HEAL_BELL", "EFFECT_PSYCHO_SHIFT", "EFFECT_JUNGLE_HEALING", "EFFECT_TAKE_HEART"}
FAILED = "but it failed"
SLEEP_PAGE = re.compile(r"woke up|fast asleep", re.I)
# what else can put a status on a move's target, by the move's user (its ability, when the target acted) or named by a page
STATUS_ABILITIES = {"static": {"par"}, "flamebody": {"brn"}, "poisonpoint": {"psn"}, "effectspore": {"slp", "par", "psn"},
                    "synchronize": {"brn", "par", "psn", "tox"}, "magicbounce": {"slp", "brn", "par", "psn", "tox"}}
STATUS_ITEMS = {"toxicorb": "tox", "flameorb": "brn"}
STATUS_PAGE = re.compile(r"static|flame body|poison point|effect spore|synchronize|magic (?:bounce|coat)|toxic (?:orb|debris|chain)"
                         r"|flame orb|poison touch", re.I)
SPEED_ABILITIES = {"gooey", "tanglinghair", "cottondown"}
HEAL_BLOCK = tuple(p for p in cph.ALL if p.name == "heal_block")    # its start and end lines (checked on the ROM)


def _effectiveness(low: str, texts: Texts = FALLBACK) -> str | None:
    """super | not_very | immune for an effectiveness page (lower case), else None. ROM: "<X> was unaffected." and
    "<X> is unaffected!" are immune too."""
    if texts.match("super_effective", low):
        return "super"
    if "not very effective" in low:
        return "not_very"
    if "doesn't affect" in low or "had no effect" in low or "unaffected" in low:
        return "immune"
    return None


def status_result(effect: str | None, was: dict | None, now: dict | None) -> bool | None:
    """Whether a status move of `effect` did its work on its target, from the target's snap rows before and after it
    (RAM): None when they cannot say (another battler, an effect with no status or stat of its own, an item used up)."""
    spec = EFFECT_MAP.get(effect or "") if effect != "EFFECT_YAWN" else None
    if not spec or spec[0] not in ("status", "drop") or not was or not now \
            or was.get("personality") != now.get("personality") or not now.get("hp"):
        return None
    if spec[0] == "drop":        # an unchanged stage may be a drop and a raise: never "failed"
        a, b = ((m.get("stages") or {}).get(spec[1]) for m in (was, now))
        return True if a is not None and b is not None and b < a else None
    a, b = was.get("status"), now.get("status")
    if b != a:
        return True if b == spec[1] else None
    if b == "slp" and (now.get("sleep") or 0) > (was.get("sleep") or 0):
        return True if spec[1] == "slp" else None       # its count only falls: it woke and was put to sleep again
    # its berry or ability may have cured one status before the next, or right after it
    return None if was.get("item") != now.get("item") or _n(now.get("ability") or "") in CURE_ABILITIES else False


def _binding(row, wrap: int = MOVE_EFFECT_WRAP) -> bool:
    return any(e.get("effect") == wrap for e in getattr(row, "secondary", None) or ())


def _ask(fn, name: str | None):
    """`fn(name)` (a ROM table lookup), None when there is no lookup or it fails: a lookup never breaks a battle."""
    try:
        return fn(name) if fn and name else None
    except Exception:  # noqa: BLE001
        return None


def said_self(low: str) -> str | None:
    """The kind of self-inflicted damage a lower-cased follow-up line of a move tells, or None."""
    return next((k for t, k in SELF_TEXT if t in low), None)


def self_kind(effect, move: str | None, said: str | None) -> str | None:
    """How a move can faint its own user: "sacrifice" | "hp_cost" | "recoil" | "crash", or None (it cannot)."""
    if said:
        return said
    try:
        return SELF_EFFECTS.get(effect(move)) if effect and move else None
    except Exception:  # noqa: BLE001 - a failed effect lookup leaves the faint as it was, never breaks a battle
        return None


def by_own_move(hit: dict, move_hit: dict) -> None:
    """Name the user's move as the cause of `hit` (a recoil residual or a self faint): the user is the attacker."""
    hit.update({k: move_hit[k] for k in ("side", "attacker", "move", "attacker_pos") if k in move_hit})
    hit["unknown"] = [k for k in hit["unknown"] if k not in ("cause", "side")]


def still_out(hit: dict, mon: dict | None) -> dict | None:
    """`mon`, who is on the seat of `hit`'s user now; None when `hit` landed turns after its use by another one."""
    return mon if not LANDED_RE.match(hit["text"]) or any(
        normalize(str(hit["attacker"])).endswith(n) for n in _names(mon)) else None


def _names(m: dict | None) -> set[str]:
    return {normalize(str(m[k])) for k in ("nickname", "species") if m and m.get(k)}


SEATS = {"you": ("you", "left", "right"), "foe": ("foe", "foe_left", "foe_right")}   # snap keys: singles, field


def side_of(name: str, snap: dict) -> str:
    """"you" | "foe" | "unknown" for the battler a text line names: the prefix decides; else a name on our side, then
    on theirs."""
    t = normalize(name) + " "
    ours, foes = (set().union(*(_names(snap.get(k)) for k in SEATS[s])) for s in ("you", "foe"))
    if side := prefix_side(name, ours, foes):
        return side
    if t.startswith(YOU_PREFIXES):
        return "you"
    n = normalize(name)
    for s in ("you", "foe"):
        if any(n in _names(snap.get(k)) for k in SEATS[s]):
            return s
    return "unknown"


def _other(s: str) -> str | None:
    return {"you": "foe", "foe": "you"}.get(s)


class HitMemory:
    """Per battler on the field (by personality), what the damage calc's told-only boosts need: the turn it came in
    (`since`, None = not seen come in), the moves that hit it since then ([move, sure]: sure = the hit named it;
    not sure = a move by the other side whose target is unknown) and its side's faint count when it came in (Supreme
    Overlord). A battler that leaves the field is forgotten. `restored`: the server restarted mid-battle, so the
    battlers seen first came in at an unknown time and earlier hits are missing."""

    def __init__(self):
        self.reset()

    def reset(self) -> None:
        self.battlers: dict[int, dict] = {}
        self.faints = {"you": 0, "foe": 0}
        self.restored = False

    def seen(self, rows: list[tuple[str, int]], turn: int) -> None:
        """`rows` = [(side, personality)] on the field now (a full read: anyone else has left)."""
        here = {p for _, p in rows}
        for p in [p for p in self.battlers if p not in here]:
            del self.battlers[p]
        for side, p in rows:
            if p not in self.battlers:
                self.battlers[p] = {"side": side, "since": None if self.restored else turn, "hit_by": [],
                                    "overlord": None if self.restored else min(5, self.faints.get(side, 0))}
        self.restored = False

    def hit(self, move: str | None, side: str, target: int | None, sure: bool = True) -> None:
        """A move by `side` hit `target` (a personality), or hit an unknown battler (None) not on `side`. `sure` False:
        whether it hit was not read."""
        if not move:
            return
        if target in self.battlers:
            self.battlers[target]["hit_by"].append([move, sure])
            return
        if target is None:
            for b in self.battlers.values():
                if side not in ("you", "foe") or b["side"] != side:
                    b["hit_by"].append([move, False])

    def faint(self, side: str) -> None:
        if side in self.faints:
            self.faints[side] += 1

    def export(self) -> dict:
        return {"battlers": {p: {**b, "hit_by": [list(h) for h in b["hit_by"]]} for p, b in self.battlers.items()},
                "faints": dict(self.faints)}


class HitTracker:
    texts = FALLBACK                         # the battle text rules (texts.py); the actor sets the ROM's on its own
    wrap = MOVE_EFFECT_WRAP                  # the engine's MOVE_EFFECT_WRAP (wrap_id); the actor sets the ROM's

    def __init__(self, sides=None, effect=None, is_item=None, move_row=None, matchup=None, party=None):
        self._sides = sides                  # () -> snap: the settled state, read when a call ends
        self._effect = effect                # move name -> its EFFECT_* name (ROM data), or None
        self._is_item = is_item              # name -> True for an item, not a move (ROM tables)
        self._move_row = move_row            # move name -> its ROM move row (`target`, `secondary`), or None
        self._matchup = matchup              # (move name, target species id) -> its type multiplier (ROM chart), or None
        self._party = party                  # personality -> its row in our party (snap keys), or None
        self.turn = 1
        self.memory = HitMemory()
        self.reset()

    def reset(self) -> None:
        self._open: dict | None = None
        self._closed: list[dict] = []
        self._prev: dict[str, dict] = {}     # side -> the last closed hit on it, until its battler moves (it survived that)
        self._own: tuple[dict, str | None, int | None] | None = None  # the last closed move: hit, self kind, user's HP
        self._volley: list[dict] = []        # the last move's closed records, until the next move: its late pages
        self._confused: str | None = None    # the battler the last "X is confused!" named, until a move is used
        self._binders: dict[tuple[str, str], tuple] = {}   # (side, binding move) -> (its user's name, its position)
        self._blocked: set[int] = set()      # personalities under Heal Block: Leech Seed heals them 0
        self._hp: dict = {}                  # `_hp_key` -> its HP when last read alive (`alive`)
        self._on: dict = {}                  # seat -> the last record on it: (hit, personality, HP a page between read)
        self._snap: dict = {}                # the last page's readable snap
        self._menu: dict = {}                # the snap at the last action menu
        self._moved: set[str] = set()        # the sides whose move was recorded since then
        self._fell: set[int] = set()         # personalities whose faint was logged
        self.fails: list[str] = []           # "But it failed!" pages of no move we read (the actor clears them)
        self.fail_of: dict | None = None     # the status move such a page followed, when its target had changed by then
        self._passing: dict = {}             # seat -> a heal-blocked battler that used Baton Pass there (it passes the block)
        self.memory.reset()

    # -- format hooks (singles) -----------------------------------------------------------------
    @staticmethod
    def _hp_key(seat: str, pid: int):
        """What tells a battler apart in `_hp`."""
        return pid

    @staticmethod
    def _on_field(snap: dict) -> list[tuple[str, int]] | None:
        """[(side, personality)] of a full read of the battlers on the field, or None (not a full read)."""
        if all((snap.get(s) or {}).get("personality") is not None for s in ("you", "foe")):
            return [(s, snap[s]["personality"]) for s in ("you", "foe")]
        return None

    @staticmethod
    def _seats(snap: dict, name: str, side: str, residual: bool) -> dict:
        """`_begin`'s where-arguments: a move by `name` on `side`, or a residual on `name` (on `side`)."""
        return {"tside": side if residual else _other(side)}

    def _named(self, o: dict, s: str, snap: dict) -> None:
        """A follow-up line of the open hit; the field reads which battler it names."""

    @staticmethod
    def _seat_of(rec: dict, o: dict | None) -> str | None:
        """The snap key of the seat a closed record targets (`o`: the open hit it was), or None."""
        return o["tside"] if o and rec is o["hit"] else None

    @staticmethod
    def _seat_named(snap: dict, name: str | None) -> str | None:
        """The snap key of the battler a text name means, or None."""
        s = side_of(name, snap) if name else "unknown"
        return s if s in ("you", "foe") else None

    def _heal_block(self, low: str, snap: dict) -> None:
        """Note who a Heal Block start line names; forget whoever an end line names."""
        for p in HEAL_BLOCK:
            if p.match not in low or not all(a in low for a in p.also) or any(n in low for n in p.not_):
                continue
            if p.kind == "vol_start":
                seat = self._seat_named(snap, low[:low.index(p.match)].strip())
                if (pid := (snap.get(seat) or {}).get("personality") if seat else None) is not None:
                    self._blocked.add(pid)
            else:
                self._blocked -= {m["personality"] for m in snap.values()
                                  if m and any(n in low for n in _names(m))}

    # -- public ---------------------------------------------------------------------------------
    def alive(self, rows) -> None:
        """`rows` = [(`_hp_key`, HP)] read now: the HP a KO is counted from when its first page is read at 0 HP."""
        self._hp.update({p: hp for p, hp in rows if p is not None and hp})

    def settled(self, snap: dict) -> None:
        """`snap` as read at the action menu: what the next page's changes are counted from."""
        self._snap = snap or self._snap
        self._menu, self._moved = snap, set()

    def _before(self, snap: dict, text: str) -> dict:
        """`snap` as a record's HP before: a battler first read at 0 HP on its page gets the HP it was last read alive
        with, marked `late`. Not for a sap: its page always comes after its HP change (`_settle_open`)."""
        if SAPPED_RE.match(text):
            return snap
        late = {s: {**m, "hp": hp, "late": True} for s, m in snap.items() if m and m.get("hp") == 0
                and (hp := self._hp.get(self._hp_key(s, m.get("personality"))))}
        return {**snap, **late} if late else snap

    def _note_on(self, seat: str | None, r: dict, o: dict, pid) -> None:
        """Keep `r`, closed now, as the last record on `seat`. A drop that should be `r`'s but was already inside the
        record before it (pages read late) makes that one's damage inferred."""
        if seat is None or pid is None:
            return
        if "hp" in r["unknown"] and r["hp_before"] == r["hp_after"] and not o["heal"] \
                and o["after"] is not o["before"] and self._hurts(r, o):
            self._blur(seat, pid, r["hp_after"])
        m = (o.get("was") or {}).get(seat) or {}
        self._on[seat] = (r, pid, m.get("hp") if m.get("personality") == pid else None)

    def _judge(self, r: dict, o: dict, mon: dict | None) -> None:
        """No page said how effective the damaging move of `r`, closed now, was on `mon`: with instant text the page can
        be skipped, so "normal" stands only when the ROM's type chart says 1x too. Else the chart's word when it did
        damage, null when that is not known; both name "effectiveness" in `unknown` (inferred, or not read).
        The miss page can be skipped too: a damaging move that took no HP (or none we saw: its target is not
        known), with no page that says why, has `missed` null
        and in `unknown` (it missed, was blocked or had no effect). So can a berry's: a hit whose target's berry is gone
        after it has no damage (its drop may be the net of the hit and a heal)."""
        # shortcut: a berry that healed no HP (Cheri, Occa) or that the hit took (Knock Off) hides the damage too; read
        # its hold effect if that loses too much
        now = o["after"].get(self._seat_of(r, o)) or {}
        if r["source"] == "move" and not o["residual"] and r["damage"] and r["hp_after"] and mon \
                and now.get("personality") == mon.get("personality") and not now.get("item") \
                and str(mon.get("item") or "").casefold().endswith("berry"):
            r["hp_after"] = None
            self._settle(r)
        if SLEEP_PAGE.search(o.get("told") or ""):
            o["told"] = None                # the start of the target's own turn: it tells nothing of this move
        self._status_or_fail(r, o, mon, now)
        if o.get("delayed"):
            r.update(result="delayed", damage=0, missed=False, unknown=[k for k in r["unknown"] if k not in ("hp", "damage")])
        if "result" in r:
            return
        residual = o["residual"] and not o.get("landing")
        if r["source"] == "move" and not residual and self._hurts(r, o) \
                and ("target" in r["unknown"] or r["hp_before"] is not None and r["hp_before"] == r["hp_after"]) and not (r["missed"] or r["crit"] or o["multi"]) \
                and r["effectiveness"] == "normal":
            r["missed"] = None
            r["unknown"].append("missed")
        if r["source"] == "move" and not o["residual"] and r["missed"] is False and not o.get("told") \
                and r["effectiveness"] == "normal" and getattr(_ask(self._move_row, r["move"]), "power", None) == 0:
            r["missed"] = None              # a status move with no page after it: its result was not read
            r["unknown"].append("missed")
        if self._matchup is None or r["effectiveness"] != "normal" or r["missed"] or r["source"] != "move" \
                or residual or not self._hurts(r, o):
            return
        x = _ask(lambda move: self._matchup(move, (mon or {}).get("species_id")), r["move"])
        if x != 1:
            r["effectiveness"] = ("super" if x > 1 else "not_very") if x and r["damage"] else None
            r["unknown"].append("effectiveness")

    def _status_or_fail(self, r: dict, o: dict, was: dict | None, now: dict) -> None:
        """Put `result` on a status move from its target's RAM or its page, and on any move its "But it failed!" page is
        of. That page is no other's only when the move did nothing: else it goes to `fails`."""
        if r["source"] != "move" or o["residual"]:
            return
        first = r["side"] not in self._moved
        self._moved.add(r["side"])
        if r["missed"] or r["effectiveness"] == "immune":
            return
        status = getattr(_ask(self._move_row, r["move"]), "power", None) == 0
        worked = True if r["damage"] and not status else None
        if status:
            if o.get("failed"):       # as it was at the page: what came after it is another move's work (its Rest)
                now = o["failed_at"].get(self._seat_of(r, o)) or now
            # with instant text the status can be in RAM when the "used" page is read: compared with the page before it
            prior = (o.get("prior") or {}).get(self._seat_of(r, o)) or {}
            known = prior.get("personality") is not None and prior["personality"] == now.get("personality")
            worked = status_result(_ask(self._effect, r["move"]), prior if known else was, now)
            menu = self._menu.get(self._seat_of(r, o)) or {}
            if worked is False and first and now.get("status") and menu.get("personality") == now.get("personality"):
                # with instant text the page before can already show what this move did: compared from the menu on too
                again = status_result(_ask(self._effect, r["move"]), menu, now)
                worked = again if again or menu.get("status") == now["status"] else worked
            worked = None if worked is False and not known or "prior" not in o else worked      # a field: too many causes
        if o.get("failed") and worked:
            self.fails.append(o["failed"])
            self.fail_of = r if status else None
        elif o.get("failed"):
            r["result"], r["damage"] = "failed", 0
            r["text"] += " " + o["failed"]
            r["unknown"] = [k for k in r["unknown"] if k != "hp"]
        elif status and worked is not None:
            r["result"] = "landed" if worked else "failed"
            if worked and o.get("told"):
                r["text"] += " " + o["told"]
            ability, told = str(now.get("ability") or "").casefold(), o.get("told") or ""
            if not worked and ability and ability in told.casefold():
                r["text"] += " " + told          # the ability's page says why
            elif not worked:
                r["missed"] = None               # a miss or a block: no page we read says which
                r["unknown"].append("missed")

    def _leaver(self, r: dict, o: dict, seat: str, mon: dict | None) -> None:
        """`mon` left `seat` while `r` was open: the seat's HP is another's. The game writes a battler's HP to its party
        slot on every hit, before the next page (hns src/battle_script_commands.c:1831), so a damaging move's record
        takes it from there ("Go! X!" after a Pursuit on our switch). Null when it is a foe or the partner's, unread, at
        0 HP, or healed by leaving (Regenerator; its ability unread: the damage is inferred)."""
        r["hp_after"], r["target_left"] = None, True
        ability = _n((mon or {}).get("ability") or "")
        if seat not in SEATS["you"] or not mon or mon.get("seat") == "partner" or ability == "regenerator" \
                or r["source"] != "move" or o["residual"] or not self._hurts(r, o):
            return
        row = _ask(self._party, mon.get("personality"))
        if row and row["hp"]:
            o["after"], r["hp_after"] = {**o["after"], seat: row}, row["hp"]
            if not ability and "damage" not in r["unknown"]:
                r["unknown"].append("damage")

    def _hurts(self, r: dict, o: dict) -> bool:
        """The record is of something that takes HP: a residual or a damaging move, not a status move."""
        return o["residual"] or r["source"] != "move" or bool(getattr(_ask(self._move_row, r["move"]), "power", 0))

    def _last_on(self, seat: str | None, pid) -> tuple[dict, int | None] | None:
        """(record, HP between) of the last record on `seat` this turn, while it can still be corrected."""
        r, p, mid = self._on.get(seat) or (None, None, None)
        return (r, mid) if r and p == pid and r["turn"] == self.turn and any(x is r for x in self._closed) else None

    def _blur(self, seat: str, pid, hp: int | None) -> None:
        last = self._last_on(seat, pid)
        if last and last[0]["damage"] and last[0]["hp_after"] == hp and "damage" not in last[0]["unknown"]:
            last[0]["unknown"].append("damage")

    def _survived(self, seat: str | None, snap: dict, split: bool = False) -> None:
        """The battler on `seat` moves or is hurt again now, so the last hit on it did not leave it at 0 HP: this page
        was read after a later drop too. The HP a page between read (inferred), else unknown. `split`: the coming
        residual's known amount can still tell the two apart (`_settle_open`)."""
        pid = ((snap.get(seat) or {}) if seat else {}).get("personality")
        if (last := self._last_on(seat, pid)) is None or last[0]["hp_after"] != 0:
            return
        r, hp = last
        none = r["missed"] or r["effectiveness"] == "immune"
        hp = r["hp_before"] if none else hp if hp and hp < (r["hp_before"] or 0) else None
        if hp is None and split:
            return
        r["hp_after"] = hp
        self._settle(r)
        if hp:
            self._hp[self._hp_key(seat, pid)] = hp
            if not none and "damage" not in r["unknown"]:
                r["unknown"].append("damage")

    def fell_unread(self, side: str) -> bool:
        """`side`'s battler is at 0 HP in the last page's RAM, its "fainted!" page was not read, and the last hit on it,
        or its own last move, can be the cause (so 0 HP is no stale read of an earlier battle)."""
        o, now = self._open, self._snap.get(side) or {}
        pid = now.get("personality")
        if now.get("hp") != 0 or pid is None or pid in self._fell:
            return False
        if o and o["tside"] == side and not o.get("self_move"):
            return o["tpid"] == pid
        if o and o["hit"]["side"] == side and o["hit"]["source"] == "move" \
                and self_kind(self._effect, o["hit"]["move"], o["said"]):
            return True
        # closed by another page (our recoil after the KO) or an earlier call (a stop at a learn prompt)
        p, own = self._prev.get(side), self._own_move(side)
        return bool(own and own[1] or p and p["turn"] == self.turn
                    and str(p["target"]).casefold().endswith(str(now.get("nickname")).casefold()))

    def unread_faint(self, side: str = "you") -> list[dict]:
        """The battle is over: the faint (`side` "foe": the KO) whose "fainted!" page was not read, as the engine can go
        straight on to the loss text or the exp page (`fell_unread`)."""
        if not self.fell_unread(side):
            return []
        name = f"{'your' if side == 'you' else 'foe'} {self._snap[side].get('nickname')}"
        return [{**self._faint(name, self._snap, ""), "basis": "hp"}]

    def _replaced(self, snap: dict) -> list[dict]:
        """The faint no page told of a battler whose seat another one has taken since the last page."""
        return [ev for s in ("you", "foe") if self._taken(self._snap.get(s), snap.get(s)) for ev in self.unread_faint(s)]

    @staticmethod
    def _taken(old: dict | None, new: dict | None) -> bool:
        """`new` is another battler than `old` on its seat: by personality or, two trainers' copies sharing one, alive
        where `old` was at 0 HP."""
        a, b = ((m or {}).get("personality") for m in (old, new))
        return None not in (a, b) and (a != b or old.get("hp") == 0 and bool(new.get("hp")))

    def feed(self, text: str, snap: dict | None) -> list[dict]:
        page = " ".join(text.split())
        if not page:                         # a page seen again is dropped by the caller (BattleActor._observe)
            return []
        snap = snap or {}
        for seat, pid in list(self._passing.items()):     # the battler Baton Pass sent in keeps the Heal Block
            new = (snap.get(seat) or {}).get("personality")
            if new is not None and new != pid:
                del self._passing[seat]
                if pid in self._blocked:
                    self._blocked.add(new)
        if (rows := self._on_field(snap)) is not None:
            self.memory.seen(rows, self.turn)
            self._blocked &= {p for _, p in rows}     # a battler that left the field left its Heal Block
        events: list[dict] = self._replaced(snap)
        if (o := self._open) is not None:    # this page is printed after the open hit's damage: HP has settled
            o["was"], o["after"] = o["after"] if "was" in o else {}, snap     # was: a page between the hit's and this
        for name in {str(m[k]) for m in snap.values() if m for k in ("nickname", "species")
                     if m.get(k) and ". " in str(m[k])}:      # "Mr. Mime" is one name, not two sentences
            page = re.sub(re.escape(name), lambda m: m.group(0).replace(". ", ".\0"), page, flags=re.I)
        for s in (x for x in SPLIT.split(page) if x):
            self._sentence(s.replace("\0", " "), snap, events)
        if self._open is not None:
            self._open["after"] = snap
        self.alive((self._hp_key(s, m["personality"]), m.get("hp")) for s, m in snap.items()
                   if m and m.get("personality") is not None)
        self._snap = snap or self._snap
        self._fell -= {m.get("personality") for m in snap.values() if m and m.get("hp")}
        return events

    def take_hits(self) -> list[dict]:
        if self._open is not None:
            settled = None
            try:
                settled = self._sides() if self._sides else None
            except Exception:  # noqa: BLE001 - a failed read leaves the last page's snapshot
                pass
            if settled:
                self._open["after"] = settled
            self._close()
        out, self._closed = self._closed, []
        return out

    # -- parsing --------------------------------------------------------------------------------
    def _sentence(self, s: str, snap: dict, events: list) -> None:
        low = s.lower()
        o = self._open
        self._heal_block(low, snap)
        if (m := FAINT_RE.match(s)):
            events.append(self._faint(m.group(1), snap, s))
            self._blocked.discard(events[-1]["personality"])
        elif (m := CONFUSED_RE.match(s)):
            self._confused = m.group(1)
        elif "hurt itself in its confusion" in low:
            # its own record on the battler "X is confused!" named (else unknown): never the open hit's damage
            self._close()
            self._volley = []
            name, self._confused = self._confused, None
            tside = side_of(name, snap) if name else "unknown"
            self._survived(self._seat_named(snap, name), snap)
            self._begin(snap, s, side=tside, attacker=name, move=None, source="confusion", target=name,
                        unknown=[] if tside != "unknown" else ["side"] + ([] if name else ["target"]),
                        **self._seats(snap, name or "", tside, True))
        elif (m := MOVE_RE.match(s)) and " to get pumped" not in low and "instructed" not in low:
            self._close()
            self._confused, self._volley = None, []
            side = side_of(m.group(1), snap)
            # "<user> used <item>!" (sText_PlayerUsedItem / sText_TrainerUsedItem): a bag item or ball, not a move;
            # a Pokémon never uses a bag item, so a trainer named like a battler on the field is still the user
            if self._is_item and self._is_item(m.group(2).strip()):
                events.append({"type": "battle_item", "user": m.group(1), "item": m.group(2).strip(), "turn": self.turn})
                return
            move, seats = m.group(2).strip(), self._seats(snap, m.group(1), side, False)
            seat = self._seat_named(snap, m.group(1))
            pid = (snap.get(seat) or {}).get("personality") if seat else None
            if seat:     # its move this turn: a Baton Pass by it passes its Heal Block, any other move ends that
                self._passing.pop(seat, None)
                if move.casefold() == "baton pass" and pid in self._blocked:
                    self._passing[seat] = pid
            self._survived(seat, snap)
            row = _ask(self._move_row, move)
            # two users of one binding move (or Future Sight) on a side: its damage names neither
            if _binding(row, self.wrap) or _ask(self._effect, move) == "EFFECT_FUTURE_SIGHT":
                user, key = (m.group(1), seats.get("apos")), (side, move.casefold())
                self._binders[key] = user if self._binders.get(key, user) == user else (None, None)
            self._begin(snap, s, side=side, attacker=m.group(1), move=move, source="move",
                        unknown=[] if side != "unknown" else ["side"], **seats)
            # Bide targets its user in the table but hits the foe when it unleashes
            if target_of(row) in NO_TARGET and _ask(self._effect, move) != "EFFECT_BIDE":
                self._open["self_move"] = True
        elif (m := LANDED_RE.match(s)):
            # a move used two turns ago hits now, whoever is on the field: its own record, no move of this turn
            self._close()
            self._volley = []
            tside, move = side_of(m.group(1), snap), m.group(2)
            side = _other(tside) or "unknown"
            att, apos = self._binders.pop((side, move.casefold()), (None, None))
            seats = self._seats(snap, m.group(1), tside, True)
            if "apos" in seats:
                seats["apos"] = apos
            self._survived(self._seat_named(snap, m.group(1)), snap)
            self._begin(snap, s, side=side, attacker=att, move=move, source="move", target=m.group(1), residual=True,
                        unknown=([] if tside != "unknown" else ["side"]) + ([] if att else ["attacker"]), **seats)
            self._open["landing"] = True
        elif (r := self._residual(s)):
            po, n0 = self._open, len(self._closed)
            if po and po.get("sap") and SAPPED_RE.match(s):
                # a sap closed by the other seat's sap: on time, that seat's HP differs between the two pages (its
                # heal, then its drain); the same HP means the first page was read late, after both
                k = self._seat_named(snap, r[0])
                was, now = (x.get(k) or {} if k else {} for x in (po["before"], snap))
                po["late"] = k is not None and k != self._seat_named(po["before"], po["hit"]["target"]) \
                    and was.get("hp") is not None and (was.get("hp"), was.get("personality")) == (
                        now.get("hp"), now.get("personality"))
            self._close()
            # the records this line closed, by seat: their HP after was read on this page (not a sap's or its heal's, nor
            # that of one that left the seat)
            folded = [(x, self._seat_of(x, po)) for x in self._closed[n0:]
                      if not SAPPED_RE.match(x["text"]) and not x.get("target_left")]
            name, source, heal, d = r
            tside = side_of(name, snap)
            side, att, move, seats = "unknown", None, None, self._seats(snap, name, tside, True)
            unknown = [] if tside != "unknown" else ["side"]
            hurt, sap = HURT_RE.match(s), bool(SAPPED_RE.match(s))
            if not sap:
                self._survived(self._seat_named(snap, name), snap, split=bool(d))
            # Leech Seed's sap: the seeder's side is the other one (its battler may have left: attacker stays null)
            if sap:
                side = _other(tside) or "unknown"
            elif hurt and _binding(_ask(self._move_row, hurt.group(2)), self.wrap):
                # a binding move's damage each turn: the move's, by its user on the other side when it was seen
                move, side, source = hurt.group(2), _other(tside) or "unknown", "move"
                att, apos = self._binders.get((side, move.casefold()), (None, None))
                if "apos" in seats:
                    seats["apos"] = apos
                unknown += [] if att else ["attacker"]
            self._begin(snap, s, side=side, attacker=att, move=move, source=source, target=name, heal=heal, d=d,
                        residual=True, unknown=unknown, **seats)
            self._open.update(sap=sap, folded=folded)
            hk = self._heal(s) if source == "item" else None
            if hk and hk[0] in ("heal_little_item", "heal_little_ability", "heal_berry"):
                self._open["hit"]["item"] = hk[1].group(2)   # the berry or held item the line names
        elif (late := self._late_page(o, low, s)) is not None:
            # a multi-hit move prints its effectiveness and "Hit N time(s)!" after its target's faint, and after what
            # the hit caused (Rough Skin): those pages are the move's, never a residual's
            for r in late:
                if eff := _effectiveness(low, self.texts):
                    r["effectiveness"], r["unknown"] = eff, [k for k in r["unknown"] if k != "effectiveness"]
                elif "multi_hit_split" not in r["unknown"]:
                    r["unknown"].append("multi_hit_split")
                r["text"] += " " + s
        elif o is not None:
            if "critical hit" in low:
                o["hit"]["crit"] = True
            elif eff := _effectiveness(low, self.texts):
                o["hit"]["effectiveness"] = eff
            elif DELAY_RE.search(s) and o["hit"]["source"] == "move":
                o["delayed"] = True
            elif o.get("landing") and FAILED in low:       # no target there, or vanilla's miss
                o["hit"]["missed"] = True
            elif self._not_its_miss(o, s, snap):
                self._lost_miss(s, snap)
                return
            # "<X> protected itself!" is the miss message of a move Protect blocked (MOVE_RESULT_MISSED)
            elif "missed" in low or "avoided" in low or "protected itself" in low:
                o["hit"]["missed"] = True
            elif (m := MULTI_RE.search(s)):
                o["multi"] = int(m.group(1))
            elif (k := said_self(low)):
                o["said"] = k
            elif o.get("self_move") and self.texts.any(SELF_HEALS, s):
                pass                        # the heal's page: `_self_heal` reads its HP change
            else:
                self._volley = []           # any other page ends the last move's late pages (see below)
                if FAILED in low and (o["hit"]["source"] != "move" or o["residual"] or o.get("told") or o.get("failed")
                                      or o["hit"]["text"] != o["page"]):
                    self.fails.append(s)    # the open move's own result was read before: this is another's
                elif FAILED in low:
                    o["failed"], o["failed_at"] = s, snap
                else:
                    o["told"] = o.get("told") or s      # it may be a status move's result
                return
            self._named(o, s, snap)
            o["hit"]["text"] += " " + s
        else:
            # a page no rule reads: the effectiveness that follows is not the last move's
            self._volley = []
            if MISSED_RE.match(s):
                self._lost_miss(s, snap)
            elif FAILED in low:
                self.fails.append(s)

    def _lost_miss(self, s: str, snap: dict) -> None:
        """Miss page `s` is of a move whose own page was not read: its own record, `move` null (the actor names it)."""
        self._close()
        self._volley = []
        m = MISSED_RE.match(s)
        if "protected itself" in s.lower():      # also what a Protect that worked prints: no miss for sure
            return
        named = side_of(m.group(1) or m.group(2), snap)
        side = named if m.group(1) else _other(named)
        if side not in ("you", "foe"):
            return
        who = snap.get(side) or {}
        self._survived(side, snap)
        self._begin(snap, s, side=side, attacker=who.get("nickname") or who.get("species"), move=None, source="move",
                    tside=_other(side), unknown=["move"])
        self._open["hit"]["missed"] = True

    def _not_its_miss(self, o: dict, s: str, snap: dict) -> bool:
        """Miss page `s` names another user than the open move's, or that user as the target: it is not that move's."""
        h = o["hit"]
        if not (m := MISSED_RE.match(s)) or o.get("landing") or o.get("self_move") and "protected itself" in s.lower():
            return False
        if o["residual"] or h["source"] != "move":
            return True                     # poison, confusion... never misses
        if h["side"] not in ("you", "foe"):
            return False
        user = h.get("attacker_pos") or h["side"]
        named = self._seat_named(snap, m.group(1) or m.group(2))
        return named is not None and (named != user if m.group(1) else named == user)

    def _late_page(self, o: dict | None, low: str, s: str) -> list[dict] | None:
        """The last move's record an effectiveness or hit-count page belongs to, when no hit of that move is open
        any more (its target fainted, or a residual it caused opened since) in the same turn; else None. One target
        only: a spread move's late page may name either target (left as before)."""
        if len(self._volley) != 1 or (o is not None and not o["residual"]) or self._volley[0]["turn"] != self.turn:
            return None
        return self._volley if _effectiveness(low, self.texts) in ("super", "not_very") or MULTI_RE.search(s) else None

    def _heal(self, s: str) -> tuple[str, re.Match] | None:
        """(key, match) of the engine's heal text `s` (texts.HEALS: Ingrain, Aqua Ring, an item's or ability's 1/16
        (Leftovers, Black Sludge, Rain Dish), an absorbing ability ("X restored HP using its Water Absorb!"), a
        berry), the first that matches in that order; group 1 is the battler, group 2 the item or ability."""
        return next(((k, m) for k in HEALS if (m := self.texts.match(k, s))), None)

    def _residual(self, s: str) -> tuple[str, str, bool, int | None] | None:
        """(battler name, source, heal, d): a residual line; d = its known amount is 1/d of max HP, or None."""
        if (m := SAPPED_RE.match(s)):
            return m.group(1), "leech_seed", False, 8
        if (hk := self._heal(s)):
            key, m = hk
            if key == "heal_ability":   # "X restored HP using its Y!": an ability (Water Absorb, Volt Absorb), not an item
                return m.group(1), "other", True, None
            if key == "heal_berry":
                return m.group(1), "item", True, None   # a berry: its amount depends on the berry
            item = key.startswith("heal_little") and m.group(2).lower() in ("leftovers", "black sludge")
            return m.group(1), "item" if item else "other", True, 16
        m = HURT_RE.match(s)
        if not m:
            return None
        if m.group(6):
            return m.group(6), "recoil", False, None
        name = m.group(1) or m.group(3)
        kw = (m.group(2) or m.group(5) or "").lower()
        # poison may be Toxic's growing amount: unknown
        for key, src, d in (("poison", "poison", None), ("burn", "burn", 16), ("recoil", "recoil", None),
                            ("sandstorm", "weather", 16), ("hail", "weather", 16)):
            if key in kw:
                return name, src, False, d
        return name, "item" if any(i in kw for i in ITEMS) else "other", False, None

    @staticmethod
    def _settle(r: dict, heal: bool = False) -> None:
        r["unknown"] = [k for k in r["unknown"] if k != "hp"]
        if r["missed"] or r["effectiveness"] == "immune":
            r["damage"] = 0
        elif r["hp_before"] is not None and r["hp_after"] is not None and (
                r["hp_after"] > r["hp_before"] if heal else r["hp_before"] > r["hp_after"]):
            r["damage"] = r["hp_before"] - r["hp_after"]      # a heal's is negative
        else:
            r["damage"] = None
            r["unknown"].append("hp")

    def _settle_open(self, r: dict, o: dict, mon: dict | None) -> None:
        """Settle a record; a residual whose own page already showed its change (read after the game applied it) is
        split by its known amount, and the move before it on the same battler, closed on that page, gets it back.
        A sap is always such a page (the engine prints it after its HP changes): its HP after is its page's."""
        if o.get("sap"):                     # a later page may already hold the next sap's heal
            r["hp_after"] = r["hp_before"] = None if o.get("late") else r["hp_before"]
            r.pop("target_left", None)
        self._settle(r, o["heal"])
        if o["heal"] and not o["d"] and r["hp_after"] is not None and r["hp_before"] == r["hp_after"] \
                and o["after"] is not o["before"]:
            # a berry's page read after its heal: the record that page closed holds the net of hit and heal
            self._unfold(o, {o.get("fixed", o.get("tside"))}, None)
        a, prev, max_hp = r["hp_after"], o["prev"], (mon or {}).get("max_hp")
        if not (o["d"] and max_hp and "hp" in r["unknown"] and a is not None and r["hp_before"] == a
                and (o.get("sap") or o["after"] is not o["before"])):   # no later read: nothing says the page was late
            return
        amt = max(1, max_hp // o["d"])
        r["hp_before"], r["damage"] = a - amt if o["heal"] else a + amt, -amt if o["heal"] else amt
        r["unknown"] = [k for k in r["unknown"] if k != "hp"] + ["damage"]   # inferred: Big Root, Dry Skin differ
        if o.get("sap"):
            if a:                            # the sap drains exactly 1/8 (Big Root changes only the heal), unless it KOs
                r["unknown"].remove("damage")
            else:
                r["hp_before"] = None        # a KO drains what was left: at most the nominal amount
            return                           # its own seat's folded record: `_unfold`
        # shortcut: only a move's record is given the amount back, upgrade if residuals stack on one page
        if prev is not None and prev["source"] == "move" and prev["hp_after"] == a and prev["damage"] != 0 \
                and any(x is prev for x in self._closed):
            prev["hp_after"] = r["hp_before"]
            self._settle(prev)
            prev["unknown"].append("damage")

    @staticmethod
    def _unfold(o: dict, seats, hp: int | None) -> None:
        """A record the sap's page closed on one of `seats` read its HP after with the sap's change inside: set it to
        `hp` (the HP before that change; None = not known) and settle it again."""
        for rec, seat in o.get("folded", ()):
            if seat is not None and seat in seats and rec["hp_after"] is not None:
                healed = rec["damage"] is not None and rec["damage"] < 0
                rec["hp_after"] = hp
                HitTracker._settle(rec, healed)

    def _sap(self, r: dict, o: dict, tseat: str | None, seat: str | None, cands=()) -> dict:
        """The sap `r` closed on `tseat`: its seat's folded record gets the drain back; returns the heal record."""
        exact = "damage" not in r["unknown"] and "hp" not in r["unknown"]
        self._unfold(o, {tseat}, r["hp_before"] if exact else None)
        return self._sap_heal(r, o, seat, cands)

    def _sap_heal(self, r: dict, o: dict, seat: str | None, cands=()) -> dict:
        """Leech Seed's heal of the seeder's seat (`seat`, a snap key; None = not known, `cands` the seats it may be)
        by what the sap `r` drained, capped at the seeder's missing HP. The engine prints the sap after both HP
        changes: the record its page closed on that seat had the heal inside, and gets it taken back out."""
        b = (o["before"].get(seat) or {}) if seat else {}
        n, exact = r["damage"] or None, "damage" not in r["unknown"] and "hp" not in r["unknown"]
        h = {**r, "source": "leech_seed", "heal": True, "target": b.get("nickname") or b.get("species"),
             "hp_before": None, "hp_after": None, "damage": -n if n else None,
             "unknown": (["heal_cap"] if n else ["damage"]) + ([] if seat else ["target"])}  # -n: at most that
        h.pop("target_left", None)
        if "target_pos" in h:
            h["target_pos"] = seat
        post, max_hp = b.get("hp"), b.get("max_hp")
        if post is None or o.get("late"):
            self._unfold(o, set(cands) if seat is None else {seat}, None)
            return h
        h["hp_after"] = post
        # Big Root heals more than the drain; under Heal Block the engine heals 0 but prints the same line
        if str(b.get("item") or "").casefold() == "big root" or b.get("personality") in self._blocked:
            h["damage"], h["unknown"] = None, ["damage"]
        elif exact and max_hp and post < max_hp:             # below full HP: the cap did not bite
            h.update(hp_before=post - n, damage=-n, unknown=[])
        self._unfold(o, {seat}, h["hp_before"])            # None when the heal is not known: then so is that
        return h

    def _self_heal(self, h: dict, was: dict | None, now: dict | None) -> dict | None:
        """The heal record of a no-target move `h` whose user's HP rose from `was` to `now` (its seat's reads, one
        battler), else None (no rise: "HP is full!", a miss, another battler on the seat)."""
        if not was or not now or was.get("personality") != now.get("personality"):
            return None
        r = {**h, "target": was.get("nickname") or was.get("species"), "hp_before": was.get("hp"),
             "hp_after": now.get("hp"), "heal": True, "unknown": list(h["unknown"])}
        self._settle(r, True)
        return r if (r["damage"] or 0) < 0 else None

    def _begin(self, snap: dict, text: str, *, tside, unknown, target=None, heal=False, d=None, residual=False,
               **kw) -> None:
        target = target or ((snap.get(tside) or {}).get("nickname") or (snap.get(tside) or {}).get("species")
                            if tside else None)
        before = self._before(snap, text)
        tgt, user = (before.get(s) or {} if s else {} for s in (tside, kw["side"]))
        hp = tgt.get("hp")
        unknown = [*unknown, "damage"] if tgt.get("late") else unknown      # inferred: read before this page
        hit = {"turn": self.turn, "side": kw.pop("side"), "attacker": kw.pop("attacker"), "move": kw.pop("move"),
               "target": target, "damage": None, "hp_before": hp, "hp_after": None, "crit": False,
               "effectiveness": "normal", "missed": False, "multi_hit_index": None, "source": kw.pop("source"),
               "text": text, "unknown": list(unknown)}
        if hit["source"] == "move" and not residual:
            self._prev.pop(hit["side"], None)
        prev = self._prev.get(tside) if hit["source"] != "move" else None
        self._open = {"hit": hit, "page": text, "prior": self._snap, "tside": tside, "before": before, "after": snap, "multi": None, "said": None,
                      "heal": heal, "d": d, "residual": residual,
                      "prev": prev if prev and prev["turn"] == self.turn else None,
                      "tpid": (snap.get(tside) or {}).get("personality") if tside else None,
                      "ahp": None if user.get("late") else user.get("hp")}

    def _close(self) -> dict | None:
        o, self._open = self._open, None
        if o is None:
            return None
        h = o["hit"]
        if self._unnamed_confusion(o):       # the one battler whose HP fell on it hurt itself
            fell = [s for s in ("you", "foe") if (m := o["before"].get(s)) and (now := o["after"].get(s))
                    and m.get("personality") == now.get("personality") and None not in (m.get("hp"), now.get("hp"))
                    and now["hp"] < m["hp"]]
            if len(fell) == 1:
                m = o["before"][fell[0]]
                self._name_confusion(h, m.get("nickname"), fell[0])
                h["hp_before"], o["tside"], o["tpid"] = m["hp"], fell[0], m.get("personality")
        if o.get("self_move"):               # its user is its target: no hit on the other side (it can faint its user)
            self._own = (h, self_kind(self._effect, h["move"], o["said"]), o["ahp"])
            s = h["side"] if h["side"] in ("you", "foe") else None
            if s and (r := self._self_heal(h, o["before"].get(s), o["after"].get(s))):
                self._closed.append(r)
            return None
        h["hp_after"] = (o["after"].get(o["tside"]) or {}).get("hp") if o["tside"] else None
        if o["tpid"] is not None and (o["after"].get(o["tside"]) or {}).get("personality") not in (None, o["tpid"]):
            self._leaver(h, o, o["tside"], o["before"].get(o["tside"]))    # forced out or switched
        if o["multi"]:
            h["unknown"].append("multi_hit_split")      # one record for the whole volley: HP is not seen per hit
        self._settle_open(h, o, o["after"].get(o["tside"]) if o["tside"] else None)
        h["hp_before"] = h["hp_before"] or None      # 0: read after the KO, never the HP before it
        self._judge(h, o, o["before"].get(o["tside"]) if o["tside"] else None)
        self._note_on(o["tside"], h, o, o["tpid"])
        self._closed.append(h)
        if h["hp_after"] == 0:
            self._hp.pop(self._hp_key(o["tside"], o["tpid"]), None)    # this record has the KO: no later one counts the same HP again
        if o.get("sap"):
            self._closed.append(self._sap(h, o, o["tside"], _other(o["tside"])))
        move = h["source"] == "move" and not o["residual"]
        if move and not h["missed"] and h["effectiveness"] != "immune" and not o.get("delayed"):
            self.memory.hit(h["move"], h["side"], o["tpid"], sure=h["missed"] is False)
        if h["source"] != "self" and o["tside"]:   # a foe the user's Explosion KOs after the user's faint is still its hit
            self._prev[o["tside"]] = h
            if h.get("target_left"):       # what comes next on the seat is another's
                del self._prev[o["tside"]]
        if h["source"] != "recoil":          # a recoil's cause is the move before it, also once it is closed
            self._own = (h, self_kind(self._effect, h["move"], o["said"]), o["ahp"]) if move else None
        if move:
            self._volley = [h]
        return h

    def _own_move(self, side: str) -> tuple[dict, str | None, int | None] | None:
        """The last closed move, when `side` used it this turn and nothing closed after it."""
        own = self._own
        return own if own and side != "unknown" and own[0]["side"] == side and own[0]["turn"] == self.turn else None

    def _carried(self, side: str, snap: dict, text: str) -> dict | None:
        """The last closed hit on `side` this turn, when it can be its faint: a call can end, or a record on the other
        side (our recoil) can come, between "X used Y!" and "Z fainted!". One handed out by an earlier call is copied,
        so it is not reported twice; one of this call that left its target alive is not the cause."""
        prev = self._prev.pop(side, None)
        ours = any(x is prev for x in self._closed)
        if prev is None or prev["turn"] != self.turn or (ours and prev["hp_after"]):
            return None
        h = prev if ours else dict(prev)
        h["text"] = f"{prev['text']} {text}".strip()
        if ours and h["hp_after"] == 0:
            return h
        h["unknown"] = [k for k in prev["unknown"] if k != "hp"]
        cur = (snap.get(side) or {}).get("hp")
        h["hp_after"] = cur
        if h["hp_before"] is not None and cur is not None and h["hp_before"] > cur:
            h["damage"] = h["hp_before"] - cur
        else:
            h["damage"], h["unknown"] = None, [*h["unknown"], "hp"]
        return h

    @staticmethod
    def _unnamed_confusion(o: dict | None) -> bool:
        """The open hit is a confusion self-hit whose battler was not named (its "is confused!" page was missed)."""
        return o is not None and o["hit"]["source"] == "confusion" and o["hit"]["target"] is None

    @staticmethod
    def _name_confusion(hit: dict, name: str, side: str) -> None:
        """The faint right after an unnamed self-hit is that battler's: it hurt itself."""
        hit.update(side=side, attacker=name, target=name)
        hit["unknown"] = [k for k in hit["unknown"] if k not in ("side", "target")]

    def _faint(self, name: str, snap: dict, text: str) -> dict:
        side = side_of(name, snap)
        o = self._open
        if self._unnamed_confusion(o) and side != "unknown":
            self._name_confusion(o["hit"], name, side)
            tgt = o["before"].get(side) or {}
            o.update(tside=side, tpid=tgt.get("personality"))
            o["hit"]["hp_before"] = tgt.get("hp")
            o["hit"]["unknown"] += ["damage"] if tgt.get("late") else []
        carried = kind = None
        # the open hit is this faint's only when it hit this Pokemon, not one that has left the seat since
        other = o is None or o["tside"] != side or o.get("self_move") or \
            None not in (pid := (snap.get(side) or {}).get("personality"), o["tpid"]) and pid != o["tpid"]
        if side != "unknown" and other:
            self._close()
            carried = self._carried(side, snap, text)
        if carried is not None:
            hit = carried
            if hit["source"] == "recoil" and (own := self._own_move(side)):
                by_own_move(hit, own[0])
                kind = "recoil"
            att = hit["side"]
        elif other:
            self._close()
            tgt = snap.get(side) or {}
            own = self._own_move(side)
            if own and own[1]:               # its own move, the last thing that happened, can faint it
                kind = own[1]
                self._begin(snap, text, tside=side, unknown=[], side=side, attacker=own[0]["attacker"],
                            move=own[0]["move"], source="self", target=tgt.get("nickname") or tgt.get("species"))
                if own[2]:
                    self._open["hit"].update(hp_before=own[2], unknown=[])
            else:
                self._begin(snap, text, tside=side if side != "unknown" else None,
                            unknown=["cause"] + (["side"] if side == "unknown" else []), side="unknown",
                            attacker=None, move=None, source="other", target=tgt.get("nickname") or tgt.get("species"))
        else:
            o["hit"]["text"] = f"{o['hit']['text']} {text}".strip()
            if o["hit"]["source"] == "recoil" and (own := self._own_move(side)):
                by_own_move(o["hit"], own[0])
                kind = "recoil"
        if carried is None:
            o = self._open
            o["after"] = snap
            att = o["hit"]["side"]
            hit = self._close()
        self.memory.faint(side)
        self._fell.add((snap.get(side) or self._snap.get(side) or {}).get("personality"))   # a failed read: the last page's
        ev = {"type": {"foe": "ko", "you": "faint"}.get(side, "faint_unknown"), "hit": hit,
              # a hit with no attacker (a Leech Seed sap) names a side, not who is on that seat now
              "attacker": still_out(hit, snap.get(att)) if att in ("you", "foe") and hit["attacker"] is not None else None, "target": snap.get(side),
              "turn": self.turn, "personality": (snap.get(side) or {}).get("personality")}
        # attacker is null by design for residual/other causes; side null means the text named no known battler
        ev["unknown"] = [k for k in ("personality", "target") if ev[k] is None] + (
            ["attacker"] if ev["attacker"] is None and att in ("you", "foe") else []) + (
            ["side"] if side == "unknown" else [])
        if kind:
            ev["self"], ev["self_kind"] = True, kind
        return ev
