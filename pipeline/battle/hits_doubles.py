"""Per-hit records in a double or partner battle: hits and faints by position and HP change, never by name alone.

`FieldHitTracker` is `HitTracker` (feed, take_hits, the text parsing) with the field's format hooks. Its snap is
{"left", "foe_left", "right", "foe_right"}: each the singles snap fields + `battler` + `seat` (None = empty).
A move's targets are the battlers (other than the attacker) whose HP dropped between its "used" page and the next
move: one record per battler (spread). The text names a side and a name; two battlers of one name on a side are told
apart by HP (the one at 0 for a faint) or left unknown. A Pokémon whose faint was logged is not matched again (by seat
and personality: twins' and partner trainers' copies share one).
Leech Seed heals the position that used it: one position of a side seen using it is the seeder, else it is unknown.
A move healing its user (Roost, Recover) writes its heal on the user's position (`target_pos` = `attacker_pos`).
"""

from __future__ import annotations

import re

from pipeline.battle.conditions import FOE_PREFIXES, YOU_PREFIXES
from pipeline.battle.field import normalize
from pipeline.battle.hits import HitTracker, _ask, _names, by_own_move, self_kind, side_of, still_out
from pipeline.rom.tables import TYPE_NAMES
from pipeline.battle.mechanics import target_of
from pipeline.battle.seats import BATTLER, POSITIONS as BATTLER_POS, hits, spread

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


def position_of(name: str, snap: dict, side: str, *, fainted: bool = False) -> str | None:
    """The position on `side` a text name means; a tie is broken by HP (at 0 for a faint, above 0 otherwise)."""
    if side not in SIDE_POS:
        return None
    want = {_strip(name), normalize(name)}      # whole too: a nickname may read like a prefix ("Wild Crab")
    cands = [p for p in SIDE_POS[side] if snap.get(p) and want & _names(snap[p])]
    if len(cands) > 1:
        cands = [p for p in cands if (snap[p].get("hp") == 0) == fainted]
    return cands[0] if len(cands) == 1 else None


def _hp(snap: dict, pos: str | None, pers=None):
    m = (snap or {}).get(pos) if pos else None
    if not m or (pers is not None and m.get("personality") != pers):
        return None           # empty, or another Pokémon took the position: no HP change to read
    return m.get("hp")


def _left(before: dict, after: dict, pos: str) -> bool:
    """Another Pokémon holds `pos` now than when the hit began."""
    p, q = (((s or {}).get(pos) or {}).get("personality") for s in (before, after))
    return None not in (p, q) and p != q


class FieldHitTracker(HitTracker):
    def reset(self) -> None:
        super().reset()
        self._last: dict[str, dict] = {}       # pos -> the last record that targeted it
        self._own: dict[str, tuple] = {}       # pos -> its last move: (hit, self kind, its HP, personality)
        self._fainted: set[tuple] = set()      # (pos, personality) of battlers whose faint was logged
        self._seeders: dict[str, set] = {}     # side -> the positions seen using Leech Seed
        self.aims: dict[str, tuple[int, str]] = {}   # pos -> (turn, the position its order picked), set by the actor
        self._move: dict | None = None         # the last move's hit (its per-target pages clear `_volley`)
        self._move_before: dict = {}           # the field snap as the last move began
        self._spared: set = set()              # positions the last move's pages say it missed / didn't affect
        self._alive: set[tuple] = set()        # (pos, personality) read above 0 HP, their faint not logged

    def _sentence(self, s: str, snap: dict, events: list) -> None:
        super()._sentence(s, snap, events)
        for rx in TARGET_TEXT:                 # read even after a faint page closed the move's record (399)
            if t := rx.search(s):
                self._spared.add(position_of(t.group(1), snap, side_of(t.group(1), snap)))

    def feed(self, text: str, snap: dict | None) -> list[dict]:
        # a battler alive at a logged faint's seat is another one: two trainers' copies can share a personality
        self._fainted -= (up := {(p, m.get("personality")) for p, m in (snap or {}).items() if m and m.get("hp")})
        events = super().feed(text, snap)
        self._fainted -= up                    # `_replaced` may have added the seat's fallen one, same personality
        self._alive |= up
        return events

    def _replaced(self, snap: dict) -> list[dict]:
        gone = {p: m for p, m in self._snap.items() if m and self._taken(m, snap.get(p))}
        return self.unread_faints(gone) if gone else []

    def unread_faints(self, rows: dict | None = None) -> list[dict]:
        """The faints no page told: each battler of `rows` (None: the last page's, ours with their party HP) at 0 HP now
        that was read alive. Only for when every faint page of the turn has passed."""
        out = []
        for p, m in (self._snap if rows is None else rows).items():
            if not m or (p, m.get("personality")) not in self._alive:
                continue
            if rows is None and p in SIDE_POS["you"] and (own := _ask(self._party, m.get("personality"))):
                m = {**m, "hp": own["hp"]}
            if m.get("hp") == 0:
                name = f"{'your' if p in SIDE_POS['you'] else 'foe'} {m.get('nickname')}"
                out.append({**self._faint(name, {**self._snap, p: m}, "", p), "basis": "hp"})
        return out

    # -- format hooks ---------------------------------------------------------------------------
    @staticmethod
    def _hp_key(seat: str, pid: int):
        return seat, pid                       # two trainers' copies can share a personality

    @staticmethod
    def _on_field(snap: dict) -> list[tuple[str, int]] | None:
        return [("you" if p in SIDE_POS["you"] else "foe", m["personality"]) for p, m in snap.items()
                if m and m.get("personality") is not None] if snap else None

    @staticmethod
    def _seats(snap: dict, name: str, side: str, residual: bool) -> dict:
        if residual:
            return {"apos": None, "fixed": position_of(name, snap, side)}
        return {"apos": position_of(name, snap, side), "fixed": None}

    @staticmethod
    def _seat_of(rec: dict, o: dict | None) -> str | None:
        return rec.get("target_pos")

    @staticmethod
    def _seat_named(snap: dict, name: str | None) -> str | None:
        return position_of(name, snap, side_of(name, snap)) if name else None

    def _lost_miss(self, s: str, snap: dict) -> None:
        """No record: which seat's move it was, and at whom, is not known in a field."""
        self._close()
        self._volley = []

    def _named(self, o: dict, s: str, snap: dict) -> None:
        for rx in TARGET_TEXT:          # the line that names who was not hurt (miss / immune / Protect)
            if (t := rx.search(s)) and o["text_pos"] is None:
                o["text_pos"] = position_of(t.group(1), snap, side_of(t.group(1), snap))

    def _begin(self, snap: dict, text: str, *, apos, fixed, unknown, target=None, heal=False, d=None, residual=False,
               **kw) -> None:
        hit = {"turn": self.turn, "side": kw.pop("side"), "attacker": kw.pop("attacker"), "move": kw.pop("move"),
               "target": target, "damage": None, "hp_before": None, "hp_after": None, "crit": False,
               "effectiveness": "normal", "missed": False, "multi_hit_index": None, "source": kw.pop("source"),
               "text": text, "unknown": list(unknown), "attacker_pos": apos, "target_pos": None}
        prev, before = self._last.get(fixed) if fixed else None, self._before(snap, text)
        if not residual and hit["source"] == "move":
            self._move_before, self._spared = before, set()
        self._open = {"hit": hit, "page": text, "before": before, "after": snap, "multi": None, "fixed": fixed,
                      "residual": residual or hit["source"] != "move", "text_pos": None, "said": None, "heal": heal, "d": d,
                      "prev": prev if prev and prev["turn"] == self.turn else None}

    def _close(self) -> list[dict]:
        o, self._open = self._open, None
        if o is None:
            return []
        b, a, h = o["before"], o["after"], o["hit"]
        dropped = [p for p in BATTLER if p != h["attacker_pos"] and (m := b.get(p))
                   and (x := _hp(b, p)) is not None and (y := _hp(a, p, m.get("personality"))) is not None
                   and y < x]
        strays = []
        if o["residual"]:
            if self._unnamed_confusion(o) and len(dropped) == 1:
                self._name_confusion(h, b[dropped[0]].get("nickname"), "you" if dropped[0] in SIDE_POS["you"] else "foe")
                o["fixed"] = dropped[0]
            tps = [o["fixed"]]
        else:
            strays = [p for p in dropped if not self._can_hit(o, p)]
            dropped = [p for p in dropped if p not in strays]
            left = [p for p in BATTLER if p != h["attacker_pos"] and _left(b, a, p) and self._can_hit(o, p)
                    and (_hp(b, p) or 0) > 0]      # a seat refilled after a faint was not forced out
            tps = [] if o.get("self_move") else dropped + left or [o["text_pos"] or self._aimed(h, b)]
            if (ap := h["attacker_pos"]):
                self._last.pop(ap, None)       # it moved after any earlier hit: that hit did not faint it
                self._own[ap] = (h, self_kind(self._effect, h["move"], o["said"]),
                                 None if (b.get(ap) or {}).get("late") else _hp(b, ap),
                                 (b.get(ap) or {}).get("personality"))
                if not h["missed"] and h["effectiveness"] != "immune" and \
                        _ask(self._effect, h["move"]) == "EFFECT_LEECH_SEED":
                    self._seeders.setdefault(h["side"], set()).add(ap)
        out = []
        for tp in tps:
            r = {**h, "unknown": list(h["unknown"]), "target_pos": tp}
            m = b.get(tp) if tp else None
            if m:
                r["target"] = m.get("nickname") or m.get("species")
            if tp is None and "target" not in r["unknown"]:
                r["unknown"].append("target")
            r["hp_before"] = _hp(b, tp)
            r["hp_after"] = _hp(a, tp, (m or {}).get("personality"))
            if (m or {}).get("late"):
                r["unknown"].append("damage")      # inferred: the HP before was read before this page
            if tp and _left(b, a, tp):
                self._leaver(r, o, tp, m)      # forced out or switched: its own HP, not the new battler's
            if o["multi"]:
                r["unknown"].append("multi_hit_split")
            self._settle_open(r, o, m)
            r["hp_before"] = r["hp_before"] or None      # 0: read after the KO, never the HP before it
            self._judge(r, o, m)
            if r["hp_after"] == 0:
                self._hp.pop(self._hp_key(tp, (m or {}).get("personality")), None)
            if not o["residual"] and not r["missed"] and r["effectiveness"] != "immune" and not o.get("delayed"):
                self.memory.hit(h["move"], h["side"], m.get("personality") if m else None, sure=r["missed"] is False)
            out.append(r)
            self._note_on(tp, r, o, (m or {}).get("personality"))
            if tp:
                self._last[tp] = r
                if r.get("target_left"):       # what comes next on the seat is another's
                    del self._last[tp]
            elif not r["missed"] and r["effectiveness"] != "immune" and self._hurts(r, o):
                for p, x in b.items():         # it hurt no one we saw: its drop may be inside an earlier record
                    if x and p != h["attacker_pos"] and (p, x.get("personality")) not in self._fainted:
                        self._blur(p, x.get("personality"), x.get("hp"))
            if o.get("sap"):
                seat = next(iter(s)) if len(s := self._seeders.get(h["side"], ())) == 1 else None
                out.append(self._sap(r, o, tp, seat, SIDE_POS.get(h["side"], ())))
        self._closed += out
        for p in strays:                       # its ally's HP fell meanwhile: by something no page told
            r = self._untold(p, b[p], _hp(b, p), _hp(a, p), "", ["side"])
            self._settle(r)
            self._closed.append(r)
            self._last[p] = r
        if o.get("self_move") and (ap := h["attacker_pos"]) and (r := self._self_heal(h, b.get(ap), a.get(ap))):
            self._closed.append({**r, "target_pos": ap})
        if not o["residual"]:
            self._volley, self._move = out, h
        return out

    def _untold(self, pos: str | None, mon: dict, before, after, text: str, unknown: list) -> dict:
        """The record of an HP change on `pos` with no known cause."""
        return {"turn": self.turn, "side": "unknown", "attacker": None, "move": None,
                "target": mon.get("nickname") or mon.get("species"), "damage": None, "hp_before": before,
                "hp_after": after, "crit": False, "effectiveness": "normal", "missed": False, "multi_hit_index": None,
                "source": "other", "text": text, "unknown": ["cause", *unknown], "attacker_pos": None, "target_pos": pos}

    def _can_hit(self, o: dict, pos: str) -> bool:
        """A change on `pos` can be the open move's: not on its user's ally, unless the move's targets reach the ally, the
        order picked it or a page names it."""
        h = o["hit"]
        ap = h["attacker_pos"]
        if not ap or BATTLER[pos] != BATTLER[ap] ^ 2 or o["text_pos"] == pos or self.aims.get(ap) == (self.turn, pos):
            return True
        row = _ask(self._move_row, h["move"])
        return row is not None and BATTLER[pos] in hits(target_of(row), BATTLER[ap], set(range(4)))

    def _aimed(self, h: dict, b: dict) -> str | None:
        """The position the game used a picked move on, when no page names it (a miss): the order's pick, or, that
        battler fainted, the one the game redirects to (1.9.3 HandleAction_UseMove: a fainted foe -> its partner;
        a fainted ally -> the foe opposite the user, else its partner). None when nothing is alive: "But it failed!"."""
        turn, pos = self.aims.get(h["attacker_pos"] or "", (None, None))
        if turn != self.turn or h["source"] != "move" or self._redirected(h, b):
            return None
        ap = BATTLER[h["attacker_pos"]]
        alive = lambda i: (_hp(b, BATTLER_POS[i]) or 0) > 0      # noqa: E731
        t = BATTLER[pos]
        if not alive(t):
            t = t ^ 2 if (t ^ ap) & 1 else (ap ^ 1 if alive(ap ^ 1) else ap ^ 3)
        return BATTLER_POS[t] if alive(t) else None

    def _redirected(self, h: dict, b: dict) -> bool:
        """Something this turn can send the move elsewhere than the pick: a Follow Me / Rage Powder used, or another
        battler with Lightning Rod (Electric) / Storm Drain (Water). The target then stays unknown."""
        if any(o[0]["turn"] == self.turn and (_ask(self._effect, o[0]["move"]) == "EFFECT_FOLLOW_ME" or
                                              (o[0]["move"] or "").casefold() in ("follow me", "rage powder"))
               for o in self._own.values()):
            return True
        row = _ask(self._move_row, h["move"])
        kind = getattr(row, "type_name", "") or TYPE_NAMES.get(getattr(row, "type", None))
        rod = {"Electric": "lightningrod", "Water": "stormdrain"}.get(kind)
        return bool(rod) and any(((m or {}).get("ability") or "").replace(" ", "").casefold() == rod
                                 for p, m in b.items() if p != h["attacker_pos"])

    def _spread_hit(self, pos: str, snap: dict) -> dict | None:
        """A spread move (ROM target both / foes_and_ally) that fainted two: the first faint page closed its record
        before the second battler's HP dropped (399), so `pos` has none. This turn's last move, when its target bits
        reach `pos`, `pos` was alive as it began and no page says it missed `pos`: a copy aimed at `pos`, at 0 HP, its
        HP before the seat's as the move began; its own effectiveness and crit null and unknown (the pages may be
        the first target's)."""
        v = self._move
        if v is None or v["turn"] != self.turn or v["source"] != "move" or not v["attacker_pos"] \
                or v["attacker_pos"] == pos or not (_hp(self._move_before, pos) or 0) > 0 or pos in self._spared \
                or _left(self._move_before, snap, pos):          # who stood there has left
            return None
        bits = target_of(_ask(self._move_row, v["move"]))
        if not spread(bits) or \
                BATTLER[pos] not in hits(bits, BATTLER[v["attacker_pos"]], set(range(4))):
            return None
        tgt = snap.get(pos) or {}
        r = {**v, "target": tgt.get("nickname") or tgt.get("species"), "target_pos": pos,
             "hp_before": _hp(self._move_before, pos), "hp_after": 0, "crit": None, "missed": False,
             "effectiveness": None, "unknown": [k for k in v["unknown"] if k != "damage"] + ["effectiveness", "crit"]
             + (["damage"] if self._move_before[pos].get("late") else [])}
        r.pop("target_left", None)
        self._settle(r)
        return r

    def _faint(self, name: str, snap: dict, text: str, pos: str | None = None) -> dict:
        side = side_of(name, snap)
        live = {p: m for p, m in snap.items() if m and (p, m.get("personality")) not in self._fainted}
        pos = pos or position_of(name, live, side, fainted=True)
        if self._unnamed_confusion(self._open) and pos:
            self._name_confusion(self._open["hit"], name, side)
            self._open["fixed"] = pos
        if self._open is not None:
            self._open["after"] = snap
            self._close()
        hit = self._last.pop(pos, None) if pos else None
        if hit is not None and hit["turn"] != self.turn:
            hit = None
        if hit is None and pos and (hit := self._spread_hit(pos, snap)) is not None:
            self._closed.append(hit)
        own = self._own.pop(pos, None) if pos else None
        if own and (own[0]["turn"] != self.turn or own[3] != (snap.get(pos) or {}).get("personality")):
            own = None
        kind = None
        if hit is not None:
            if not any(r is hit for r in self._closed):       # handed out by an earlier call: a copy, re-read
                hit = {**hit, "unknown": list(hit["unknown"]), "hp_after": _hp(snap, pos)}
                self._settle(hit)
            hit["text"] = f"{hit['text']} {text}".strip()
            if hit["source"] == "recoil" and own:
                by_own_move(hit, own[0])
                kind = "recoil"
        else:
            tgt, was = (x.get(pos) or {} for x in (snap, self._before(snap, text)))
            hit = self._untold(pos, tgt, was.get("hp") or None, tgt.get("hp"), text,
                               (["side"] if side == "unknown" else []) + ([] if pos else ["target"])
                               + (["damage"] if was.get("late") else []))
            if own and own[1]:                 # nothing hit it after its own move, and that move can faint it
                kind = own[1]
                by_own_move(hit, own[0])
                hit["source"] = "self"
                if own[2]:
                    hit.update(hp_before=own[2], unknown=[k for k in hit["unknown"] if k != "damage"])
            self._settle(hit)
            self._closed.append(hit)
        target = snap.get(pos) if pos else None
        seat = (target or {}).get("seat") or side
        att = still_out(hit, snap.get(hit["attacker_pos"])) if hit.get("attacker_pos") else None
        ev = {"type": EVENT_TYPE.get(seat, "faint_unknown"), "hit": hit, "attacker": att, "target": target,
              "turn": self.turn, "personality": (target or {}).get("personality"), "pos": pos}
        if ev["personality"] is not None:
            self._fainted.add((pos, ev["personality"]))
            self._alive.discard((pos, ev["personality"]))
        self.memory.faint(side)
        ev["unknown"] = [k for k in ("personality", "target", "pos") if ev[k] is None] + (
            ["attacker"] if att is None and hit["side"] in ("you", "foe") else []) + (
            ["side"] if side == "unknown" else [])
        if kind:
            ev["self"], ev["self_kind"] = True, kind
        return ev
