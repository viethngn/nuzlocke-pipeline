"""Per-hit records in a double or partner battle: hits and faints by position and HP change, never by name alone.

`FieldHitTracker` has the `HitTracker` surface (`feed`, `take_hits`, `reset`, `turn`). Its snap is
{"left", "foe_left", "right", "foe_right"}: each the singles snap fields + `battler` + `seat` (None = empty).
A move's targets are the battlers (other than the attacker) whose HP dropped between its "used" page and the next
move: one record per battler (spread). The text names a side and a name; two battlers of one name on a side are told
apart by HP (the one at 0 for a faint) or left unknown. A Pokémon whose faint was logged is not matched again.
"""

from __future__ import annotations

import re

from pipeline.battle.conditions import FOE_PREFIXES, MOVE_RE, YOU_PREFIXES
from pipeline.battle.field import normalize
from pipeline.battle.hits import (FAINT_RE, ITEM_USERS, MULTI_RE, SPLIT, HitMemory, HitTracker, _names, by_own_move,
                                  said_self, self_kind)
from pipeline.battle.seats import BATTLER

SIDE_POS = {"you": ("left", "right"), "foe": ("foe_left", "foe_right")}
PREFIXES = sorted(FOE_PREFIXES + YOU_PREFIXES, key=len, reverse=True)
TARGET_TEXT = (re.compile(r"doesn't affect (.+?)[.…!]*$", re.I), re.compile(r"^(.+?) avoided the attack", re.I),
               re.compile(r"^(.+?) (?:is|was) unaffected", re.I), re.compile(r"^(.+?) protected itself", re.I))
EVENT_TYPE = {"foe": "ko", "you": "faint", "partner": "partner_faint"}


def snap_row(m, battler: int, seat: str) -> dict:
    """One battler of the field snap (the singles `_hit_snap` fields + battler + seat)."""
    return {"personality": m.personality, "species": m.name, "species_id": m.species_id, "nickname": m.nickname,
            "level": m.level, "hp": m.hp, "max_hp": m.max_hp, "status": m.status.get("name"),
            "stages": dict(m.boosts), "item": m.item, "ability": m.ability or None, "battler": battler, "seat": seat}


def _strip(name: str) -> str:
    t = normalize(name)
    for p in PREFIXES:
        if (t + " ").startswith(p):
            return t[len(p):].strip()
    return t


def side_of(name: str, snap: dict) -> str:
    """"you" | "foe" | "unknown": the prefix decides; else a name on our side, then on theirs."""
    t = normalize(name) + " "
    if t.startswith(FOE_PREFIXES):
        return "foe"
    if t.startswith(YOU_PREFIXES):
        return "you"
    n = normalize(name)
    for s in ("you", "foe"):
        if any(n in _names(snap.get(p)) for p in SIDE_POS[s]):
            return s
    return "unknown"


def position_of(name: str, snap: dict, side: str, *, fainted: bool = False) -> str | None:
    """The position on `side` a text name means; a tie is broken by HP (at 0 for a faint, above 0 otherwise)."""
    if side not in SIDE_POS:
        return None
    n = _strip(name)
    cands = [p for p in SIDE_POS[side] if snap.get(p) and n in _names(snap[p])]
    if len(cands) > 1:
        cands = [p for p in cands if (snap[p].get("hp") == 0) == fainted]
    return cands[0] if len(cands) == 1 else None


def _hp(snap: dict, pos: str | None, pers=None):
    m = (snap or {}).get(pos) if pos else None
    if not m or (pers is not None and m.get("personality") != pers):
        return None           # empty, or another Pokémon took the position: no HP change to read
    return m.get("hp")


class FieldHitTracker:
    _residual = staticmethod(HitTracker._residual)

    def __init__(self, sides=None, effect=None):
        self._sides = sides                    # () -> snap: the settled field, read when a call ends
        self._effect = effect                  # move name -> its EFFECT_* name (ROM data), or None
        self.turn = 1
        self.memory = HitMemory()
        self.reset()

    def reset(self) -> None:
        self.memory.reset()
        self._open: dict | None = None
        self._closed: list[dict] = []
        self._last: dict[str, dict] = {}       # pos -> the last record that targeted it
        self._own: dict[str, tuple] = {}       # pos -> its last move: (hit, self kind, its HP, personality)
        self._fainted: set[int] = set()        # personalities whose faint was logged

    # -- public ---------------------------------------------------------------------------------
    def feed(self, text: str, snap: dict | None) -> list[dict]:
        page = " ".join(text.split())
        if not page:
            return []
        snap = snap or {}
        if snap:
            self.memory.seen([("you" if p in SIDE_POS["you"] else "foe", m["personality"]) for p, m in snap.items()
                              if m and m.get("personality") is not None], self.turn)
        if self._open is not None:
            self._open["after"] = snap
        events: list[dict] = []
        for name in {str(m[k]) for m in snap.values() if m for k in ("nickname", "species")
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
            events.append(self._faint(m.group(1), snap, s))
        elif (m := MOVE_RE.match(s)) and " to get pumped" not in low and "instructed" not in low:
            self._close()
            side = side_of(m.group(1), snap)
            if side == "unknown" and m.group(1) in ITEM_USERS:
                return
            self._begin(snap, s, side=side, attacker=m.group(1), move=m.group(2).strip(), source="move",
                        apos=position_of(m.group(1), snap, side), fixed=None,
                        unknown=[] if side != "unknown" else ["side"])
        elif (r := self._residual(s)):
            self._close()
            name, source = r
            tside = side_of(name, snap)
            self._begin(snap, s, side="unknown", attacker=None, move=None, source=source, apos=None,
                        fixed=position_of(name, snap, tside), target=name,
                        unknown=[] if tside != "unknown" else ["side"])
        elif o is not None:
            if "critical hit" in low:
                o["hit"]["crit"] = True
            elif "super effective" in low:
                o["hit"]["effectiveness"] = "super"
            elif "not very effective" in low:
                o["hit"]["effectiveness"] = "not_very"
            elif "doesn't affect" in low or "had no effect" in low or "unaffected" in low:
                o["hit"]["effectiveness"] = "immune"
            elif "missed" in low or "avoided" in low:
                o["hit"]["missed"] = True
            elif (m := MULTI_RE.search(s)):
                o["multi"] = int(m.group(1))
            elif (k := said_self(low)):
                o["said"] = k
            elif "protected itself" not in low:
                return
            for rx in TARGET_TEXT:          # the line that names who was not hurt (miss / immune / Protect)
                if (t := rx.search(s)) and o["text_pos"] is None:
                    o["text_pos"] = position_of(t.group(1), snap, side_of(t.group(1), snap))
            o["hit"]["text"] += " " + s

    def _begin(self, snap: dict, text: str, *, apos, fixed, unknown, target=None, **kw) -> None:
        hit = {"turn": self.turn, "side": kw.pop("side"), "attacker": kw.pop("attacker"), "move": kw.pop("move"),
               "target": target, "damage": None, "hp_before": None, "hp_after": None, "crit": False,
               "effectiveness": "normal", "missed": False, "multi_hit_index": None, "source": kw.pop("source"),
               "text": text, "unknown": list(unknown), "attacker_pos": apos, "target_pos": None}
        self._open = {"hit": hit, "before": snap, "after": snap, "multi": None, "fixed": fixed,
                      "residual": hit["source"] != "move", "text_pos": None, "said": None}

    def _close(self) -> list[dict]:
        o, self._open = self._open, None
        if o is None:
            return []
        b, a, h = o["before"], o["after"], o["hit"]
        if o["residual"]:
            tps = [o["fixed"]]
        else:
            dropped = [p for p in BATTLER if p != h["attacker_pos"] and (m := b.get(p))
                       and (x := _hp(b, p)) is not None and (y := _hp(a, p, m.get("personality"))) is not None
                       and y < x]
            tps = dropped or [o["text_pos"]]
            if (ap := h["attacker_pos"]):
                self._last.pop(ap, None)       # it moved after any earlier hit: that hit did not faint it
                self._own[ap] = (h, self_kind(self._effect, h["move"], o["said"]), _hp(b, ap),
                                 (b.get(ap) or {}).get("personality"))
        out = []
        for tp in tps:
            r = {**h, "unknown": list(h["unknown"]), "target_pos": tp}
            m = b.get(tp) if tp else None
            if m:
                r["target"] = m.get("nickname") or m.get("species")
            if tp is None:
                r["unknown"].append("target")
            r["hp_before"] = _hp(b, tp)
            r["hp_after"] = _hp(a, tp, (m or {}).get("personality"))
            if o["multi"]:
                r["unknown"].append("multi_hit_split")
            self._settle(r)
            if not o["residual"] and not r["missed"] and r["effectiveness"] != "immune":
                self.memory.hit(h["move"], h["side"], m.get("personality") if m else None)
            out.append(r)
            if tp:
                self._last[tp] = r
        self._closed += out
        return out

    @staticmethod
    def _settle(r: dict) -> None:
        r["unknown"] = [k for k in r["unknown"] if k != "hp"]
        if r["missed"] or r["effectiveness"] == "immune":
            r["damage"] = 0
        elif r["hp_before"] is not None and r["hp_after"] is not None and r["hp_before"] > r["hp_after"]:
            r["damage"] = r["hp_before"] - r["hp_after"]
        else:
            r["damage"] = None
            r["unknown"].append("hp")

    def _faint(self, name: str, snap: dict, text: str) -> dict:
        side = side_of(name, snap)
        live = {p: m for p, m in snap.items() if m and m.get("personality") not in self._fainted}
        pos = position_of(name, live, side, fainted=True)
        if self._open is not None:
            self._open["after"] = snap
            self._close()
        hit = self._last.pop(pos, None) if pos else None
        if hit is not None and hit["turn"] != self.turn:
            hit = None
        own = self._own.pop(pos, None) if pos else None
        if own and (own[0]["turn"] != self.turn or own[3] != (snap.get(pos) or {}).get("personality")):
            own = None
        kind = None
        if hit is not None:
            if not any(r is hit for r in self._closed):       # handed out by an earlier call: a copy, re-read
                hit = {**hit, "unknown": list(hit["unknown"]), "hp_after": _hp(snap, pos)}
                self._settle(hit)
            hit["text"] += " " + text
            if hit["source"] == "recoil" and own:
                by_own_move(hit, own[0])
                kind = "recoil"
        else:
            tgt = snap.get(pos) or {}
            hit = {"turn": self.turn, "side": "unknown", "attacker": None, "move": None,
                   "target": tgt.get("nickname") or tgt.get("species"), "damage": None,
                   "hp_before": tgt.get("hp"), "hp_after": tgt.get("hp"), "crit": False, "effectiveness": "normal",
                   "missed": False, "multi_hit_index": None, "source": "other", "text": text,
                   "unknown": ["cause"] + (["side"] if side == "unknown" else []) + ([] if pos else ["target"]),
                   "attacker_pos": None, "target_pos": pos}
            if own and own[1]:                 # nothing hit it after its own move, and that move can faint it
                kind = own[1]
                by_own_move(hit, own[0])
                hit.update(source="self", hp_before=own[2])
            self._settle(hit)
            self._closed.append(hit)
        target = snap.get(pos) if pos else None
        seat = (target or {}).get("seat") or side
        att = snap.get(hit["attacker_pos"]) if hit.get("attacker_pos") else None
        ev = {"type": EVENT_TYPE.get(seat, "faint_unknown"), "hit": hit, "attacker": att, "target": target,
              "turn": self.turn, "personality": (target or {}).get("personality"), "pos": pos}
        if ev["personality"] is not None:
            self._fainted.add(ev["personality"])
        self.memory.faint(side)
        ev["unknown"] = [k for k in ("personality", "target", "pos") if ev[k] is None] + (
            ["attacker"] if att is None and hit["side"] in ("you", "foe") else []) + (
            ["side"] if side == "unknown" else [])
        if kind:
            ev["self"], ev["self_kind"] = True, kind
        return ev
