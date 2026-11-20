"""Per-hit records from battle text pages and RAM snapshots.

Text is the record of what happened; HP is best effort (spec M5d, "My calls after the builder check"). The tracker
only reads: `feed(text, snap)` once per new text page, `take_hits()` at the end of a call. A hit stays open while
its follow-up pages (crit, effectiveness, miss, "Hit N time(s)!", "fainted!") arrive and closes on the next move,
residual damage or `take_hits`; its damage is the target's HP at the hit's own page minus the last settled HP seen.
`snap` = {"you": {...}, "foe": {...}} (personality, species, nickname, level, hp, max_hp, status, stages, item,
ability); a missing value is None. A side or source the text does not make clear is "unknown"/"other", never a guess.
"""

from __future__ import annotations

import re

from pipeline.battle.conditions import FOE_PREFIXES, MOVE_RE, YOU_PREFIXES
from pipeline.battle.field import normalize

SPLIT = re.compile(r"(?<=[!.…])\s+")
FAINT_RE = re.compile(r"^(.+?) fainted!")
HURT_RE = re.compile(r"^(.+?) (?:was|is) (?:hurt|damaged) by (.+?)[!.]|^(.+?) is (buffeted|pelted) by (.+?)[!.]"
                     r"|^(.+?) is hit with recoil")
SAPPED_RE = re.compile(r"^(.+?)'s health is sapped by ")
MULTI_RE = re.compile(r"hit (\d+) time", re.I)
ITEM_USERS = ("You", "WALLY")      # "You used X!" / "WALLY used X!": a bag item or ball, not a move (battle_message.c)
ITEMS = ("life orb", "rocky helmet", "sticky barb", "black sludge", "jaboca", "rowap")
# A faint its user's own move caused (item 83), by the move's effect (expansion 1.9.3 src/data/moves_info.h:
# Self-Destruct, Explosion and Misty Explosion are EFFECT_EXPLOSION, Lunar Dance is EFFECT_HEALING_WISH, Steel Beam and
# Chloroblast EFFECT_MAX_HP_50_RECOIL, Struggle EFFECT_RECOIL_HP_25) or by text (src/battle_message.c): sText_PkmnCrashed
# "kept going and crashed!" (a missed High Jump Kick), sText_PkmnLaidCurse "cut its own HP and laid a CURSE" (a Ghost's
# Curse; Belly Drum's "cut its own HP and maximized" cannot faint), sText_PkmnHitWithRecoil "is hit with recoil!" (HURT_RE).
SELF_EFFECTS = {"EFFECT_EXPLOSION": "sacrifice", "EFFECT_MEMENTO": "sacrifice", "EFFECT_HEALING_WISH": "sacrifice",
                "EFFECT_FINAL_GAMBIT": "sacrifice", "EFFECT_MIND_BLOWN": "hp_cost", "EFFECT_MAX_HP_50_RECOIL": "hp_cost",
                "EFFECT_RECOIL_HP_25": "recoil"}
SELF_TEXT = (("kept going and crashed", "crash"), ("cut its own hp and laid a curse", "hp_cost"))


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


def _names(m: dict | None) -> set[str]:
    return {normalize(str(m[k])) for k in ("nickname", "species") if m and m.get(k)}


def side_of(name: str, snap: dict) -> str:
    """"you" | "foe" | "unknown" for the battler a text line names (prefix words decide ties)."""
    t = normalize(name) + " "
    if t.startswith(FOE_PREFIXES):
        return "foe"
    if t.startswith(YOU_PREFIXES):
        return "you"
    n = normalize(name)
    for s in ("you", "foe"):
        if n in _names(snap.get(s)):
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

    def hit(self, move: str | None, side: str, target: int | None) -> None:
        """A move by `side` hit `target` (a personality), or hit an unknown battler (None) not on `side`."""
        if not move:
            return
        if target in self.battlers:
            self.battlers[target]["hit_by"].append([move, True])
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
    def __init__(self, sides=None, effect=None):
        self._sides = sides                  # () -> snap: the settled state, read when a call ends
        self._effect = effect                # move name -> its EFFECT_* name (ROM data), or None
        self.turn = 1
        self.memory = HitMemory()
        self._open: dict | None = None
        self._closed: list[dict] = []
        self._prev: tuple[dict, str | None] | None = None   # the last closed hit and its target side
        self._own: tuple[dict, str | None, int | None] | None = None  # the last closed move: hit, self kind, user's HP

    def reset(self) -> None:
        self._open, self._closed, self._prev, self._own = None, [], None, None
        self.memory.reset()

    # -- public ---------------------------------------------------------------------------------
    def feed(self, text: str, snap: dict | None) -> list[dict]:
        page = " ".join(text.split())
        if not page:                         # a page seen again is dropped by the caller (BattleActor._observe)
            return []
        snap = snap or {}
        if all((snap.get(s) or {}).get("personality") is not None for s in ("you", "foe")):
            self.memory.seen([(s, snap[s]["personality"]) for s in ("you", "foe")], self.turn)
        if self._open is not None:           # this page is printed after the open hit's damage: HP has settled
            self._open["after"] = snap
        events: list[dict] = []
        for name in {str(m[k]) for m in (snap.get("you"), snap.get("foe")) if m for k in ("nickname", "species")
                     if m.get(k) and ". " in str(m[k])}:      # "Mr. Mime" is one name, not two sentences
            page = re.sub(re.escape(name), lambda m: m.group(0).replace(". ", ".\0"), page, flags=re.I)
        for s in (x for x in SPLIT.split(page) if x):
            self._sentence(s.replace("\0", " "), snap, events)
        if self._open is not None:
            self._open["after"] = snap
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
        if (m := FAINT_RE.match(s)):
            events.append(self._faint(side_of(m.group(1), snap), snap, s))
        elif (m := MOVE_RE.match(s)) and " to get pumped" not in low and "instructed" not in low:
            self._close()
            side = side_of(m.group(1), snap)
            # shortcut: only the player's and Wally's item texts are known; a trainer's "<CLASS> <NAME> used X!"
            # still logs an unknown-side hit, upgrade when the opposing trainer's name reaches the tracker
            if side == "unknown" and m.group(1) in ITEM_USERS:
                return
            self._begin(snap, s, side=side, attacker=m.group(1), move=m.group(2).strip(), source="move",
                        tside=_other(side), unknown=[] if side != "unknown" else ["side"])
        elif (r := self._residual(s)):
            self._close()
            name, source = r
            tside = side_of(name, snap)
            self._begin(snap, s, side="unknown", attacker=None, move=None, source=source, target=name, tside=tside,
                        unknown=[] if tside != "unknown" else ["side"])
        elif o is not None:
            if "critical hit" in low:
                o["hit"]["crit"] = True
            elif "super effective" in low:
                o["hit"]["effectiveness"] = "super"
            elif "not very effective" in low:
                o["hit"]["effectiveness"] = "not_very"
            elif "doesn't affect" in low or "had no effect" in low or "is unaffected" in low:
                o["hit"]["effectiveness"] = "immune"
            elif "missed" in low or "avoided" in low:
                o["hit"]["missed"] = True
            elif (m := MULTI_RE.search(s)):
                o["multi"] = int(m.group(1))
            elif (k := said_self(low)):
                o["said"] = k
            else:
                return
            o["hit"]["text"] += " " + s

    @staticmethod
    def _residual(s: str) -> tuple[str, str] | None:
        if (m := SAPPED_RE.match(s)):
            return m.group(1), "other"
        m = HURT_RE.match(s)
        if not m:
            return None
        if m.group(6):
            return m.group(6), "recoil"
        name = m.group(1) or m.group(3)
        kw = (m.group(2) or m.group(5) or "").lower()
        for key, src in (("poison", "poison"), ("burn", "burn"), ("recoil", "recoil"), ("sandstorm", "weather"),
                         ("hail", "weather")):
            if key in kw:
                return name, src
        return name, "item" if any(i in kw for i in ITEMS) else "other"

    def _begin(self, snap: dict, text: str, *, tside, unknown, target=None, **kw) -> None:
        target = target or ((snap.get(tside) or {}).get("nickname") or (snap.get(tside) or {}).get("species")
                            if tside else None)
        hp = (snap.get(tside) or {}).get("hp") if tside else None
        hit = {"turn": self.turn, "side": kw.pop("side"), "attacker": kw.pop("attacker"), "move": kw.pop("move"),
               "target": target, "damage": None, "hp_before": hp, "hp_after": None, "crit": False,
               "effectiveness": "normal", "missed": False, "multi_hit_index": None, "source": kw.pop("source"),
               "text": text, "unknown": list(unknown)}
        self._open = {"hit": hit, "tside": tside, "after": snap, "multi": None, "said": None,
                      "tpid": (snap.get(tside) or {}).get("personality") if tside else None,
                      "ahp": (snap.get(hit["side"]) or {}).get("hp") if hit["side"] in ("you", "foe") else None}

    def _close(self) -> dict | None:
        o, self._open = self._open, None
        if o is None:
            return None
        h = o["hit"]
        cur = (o["after"].get(o["tside"]) or {}).get("hp") if o["tside"] else None
        h["hp_after"] = cur
        if o["multi"]:
            h["unknown"].append("multi_hit_split")      # one record for the whole volley: HP is not seen per hit
        if h["missed"] or h["effectiveness"] == "immune":
            h["damage"] = 0
        elif h["hp_before"] is not None and cur is not None and h["hp_before"] > cur:
            h["damage"] = h["hp_before"] - cur
        else:
            h["unknown"].append("hp")
        self._closed.append(h)
        if h["source"] == "move" and not h["missed"] and h["effectiveness"] != "immune":
            self.memory.hit(h["move"], h["side"], o["tpid"])
        if h["source"] != "self":            # a foe the user's Explosion KOs after the user's faint is still its hit
            self._prev = (h, o["tside"])
        self._own = (h, self_kind(self._effect, h["move"], o["said"]), o["ahp"]) if h["source"] == "move" else None
        return h

    def _own_move(self, side: str) -> tuple[dict, str | None, int | None] | None:
        """The last closed move, when `side` used it this turn and nothing closed after it."""
        own = self._own
        return own if own and side != "unknown" and own[0]["side"] == side and own[0]["turn"] == self.turn else None

    def _carried(self, side: str, snap: dict, text: str) -> dict | None:
        """The hit closed at the end of an earlier call, when it targeted `side` in this turn: a call can end between
        "X used Y!" and "Z fainted!", and the faint still belongs to that move. A copy, so the hit already handed
        out is not reported twice."""
        prev, self._prev = self._prev, None
        if prev is None or prev[1] != side or prev[0]["turn"] != self.turn:
            return None
        h = {**prev[0], "unknown": [k for k in prev[0]["unknown"] if k != "hp"], "text": prev[0]["text"] + " " + text}
        cur = (snap.get(side) or {}).get("hp")
        h["hp_after"] = cur
        if h["hp_before"] is not None and cur is not None and h["hp_before"] > cur:
            h["damage"] = h["hp_before"] - cur
        else:
            h["damage"], h["unknown"] = None, [*h["unknown"], "hp"]
        return h

    def _faint(self, side: str, snap: dict, text: str) -> dict:
        o = self._open
        carried = kind = None
        if o is None and side != "unknown":
            carried = self._carried(side, snap, text)
        if carried is not None:
            hit, att = carried, carried["side"]
        elif o is None or o["tside"] != side:
            self._close()
            tgt = snap.get(side) or {}
            own = self._own_move(side)
            if own and own[1]:               # its own move, the last thing that happened, can faint it
                kind = own[1]
                self._begin(snap, text, tside=side, unknown=[], side=side, attacker=own[0]["attacker"],
                            move=own[0]["move"], source="self", target=tgt.get("nickname") or tgt.get("species"))
                self._open["hit"]["hp_before"] = own[2]
            else:
                self._begin(snap, text, tside=side if side != "unknown" else None,
                            unknown=["cause"] + (["side"] if side == "unknown" else []), side="unknown",
                            attacker=None, move=None, source="other", target=tgt.get("nickname") or tgt.get("species"))
        else:
            o["hit"]["text"] += " " + text
            if o["hit"]["source"] == "recoil" and (own := self._own_move(side)):
                by_own_move(o["hit"], own[0])
                kind = "recoil"
        if carried is None:
            o = self._open
            o["after"] = snap
            att = o["hit"]["side"]
            hit = self._close()
        self.memory.faint(side)
        ev = {"type": {"foe": "ko", "you": "faint"}.get(side, "faint_unknown"), "hit": hit,
              "attacker": snap.get(att) if att in ("you", "foe") else None, "target": snap.get(side),
              "turn": self.turn, "personality": (snap.get(side) or {}).get("personality")}
        # attacker is null by design for residual/other causes; side null means the text named no known battler
        ev["unknown"] = [k for k in ("personality", "target") if ev[k] is None] + (
            ["attacker"] if ev["attacker"] is None and att in ("you", "foe") else []) + (
            ["side"] if side == "unknown" else [])
        if kind:
            ev["self"], ev["self_kind"] = True, kind
        return ev
