"""RunLedger: the run's Nuzlocke state as a fold over events.jsonl (never stored separately)."""
from __future__ import annotations

from typing import Callable, Iterable


class RunLedger:
    def __init__(self, area_of_map: dict | Callable | None = None, families: dict[int, int] | None = None):
        self.area_of_map = area_of_map or {}
        self.families = families or {}
        self.areas_used: dict[str, str] = {}        # area key -> event id that used it
        self.families_caught: set[int] = set()
        self.party_mons: dict[int, dict] = {}        # personality -> {species, family, nickname, level}
        self.dead: dict[int, str] = {}               # personality -> death event id
        self.faints: dict[int, str] = {}             # personality -> its faint event id, until the death is written
        self.nicknames: set[str] = set()
        self.unnamed: set[int] = set()               # caught, no nickname yet (until a `nickname` event)
        self._enc_area: dict[str, str | None] = {}   # encounter event id -> its area key
        self.run_over = False
        self.badges = 0
        self.battle_kind: str | None = None          # kind of the battle in progress
        self.open_encounter: dict | None = None      # the encounter event's data plus its id
        self._trainer: str | None = None             # the trainer text of the battle in progress
        self._lead: int | None = None                # the lead species of the battle in progress (None: unread)
        # (badges, trainer text or None, outcome, lead species or None) of each trainer battle's end: the evidence
        # past the last badge
        self.trainer_battles: list[tuple[int, str | None, str | None, int | None]] = []

    @classmethod
    def from_events(cls, events: Iterable[dict], area_of_map=None, families=None) -> "RunLedger":
        led = cls(area_of_map, families)
        for e in events:
            led.apply(e)
        return led

    def area_for(self, map_) -> str | None:
        if map_ is None:
            return None
        if callable(self.area_of_map):
            return self.area_of_map(map_)
        return self.area_of_map.get(f"{map_[0]}.{map_[1]}")

    def apply(self, ev: dict) -> None:
        t, d = ev.get("type"), ev.get("data") or {}
        if t == "battle_start":
            self.battle_kind = d.get("kind")
            self._trainer = d.get("trainer")
            opp = d.get("opponent") or []
            self._lead = opp[0].get("species") if opp and isinstance(opp[0], dict) else None
        elif t == "battle_end":
            if self.battle_kind == "trainer":
                self.trainer_battles.append((self.badges, self._trainer, d.get("outcome"), self._lead))
            self.battle_kind = None
            self.open_encounter = None
        elif t == "encounter":
            self.open_encounter = {**d, "id": ev.get("id")}
            self._enc_area[ev.get("id")] = d.get("area_key")
            self.battle_kind = "wild"
            if d.get("uses_area") and d.get("area_key"):
                self.areas_used[d["area_key"]] = ev.get("id")
        elif t == "encounter_end":
            self.open_encounter = None
            self.battle_kind = None
        elif t == "catch":
            self._owned(d, "catch", self._enc_area.get(d.get("encounter")))
            if d.get("personality") is not None and not d.get("nickname"):
                self.unnamed.add(d["personality"])
        elif t == "nickname":
            p = d.get("personality")
            if d.get("name"):
                self.nicknames.add(d["name"])
            if p is not None:
                self.party_mons.setdefault(p, {})["nickname"] = d.get("name")
                self.unnamed.discard(p)
        elif t == "gift":
            self._owned(d, "gift", d.get("area_key"))
            if d.get("counts") and d.get("area_key"):
                self.areas_used[d["area_key"]] = ev.get("id")
        elif t == "faint":
            if d.get("personality") is not None:
                self.faints[d["personality"]] = ev.get("id")
        elif t == "death":
            self.dead[d["personality"]] = ev.get("id")
            self.faints.pop(d["personality"], None)
        elif t == "badge":
            self.badges = max(self.badges, int(d.get("badge") or 0))
        elif t == "run_end":
            self.run_over = True

    def _owned(self, d: dict, via: str | None = None, area_key: str | None = None) -> None:
        fam = d.get("family")
        if fam is None and d.get("species") is not None:
            fam = self.families.get(d["species"])
        if fam is not None:
            self.families_caught.add(fam)
        if d.get("personality") is not None:
            self.party_mons[d["personality"]] = {k: d.get(k) for k in ("species", "family", "nickname", "level")}
            self.party_mons[d["personality"]].update(via=via, area_key=area_key)
        if d.get("nickname"):
            self.nicknames.add(d["nickname"])

    def summary(self) -> dict:
        oe = self.open_encounter
        return {"areas_used": len(self.areas_used), "families_caught": len(self.families_caught),
                "dead": [self.party_mons.get(p, {}).get("nickname") or str(p) for p in self.dead],
                "open_encounter": None if not oe else {"verdict": oe.get("verdict"), "species": oe.get("species")},
                "run_over": self.run_over}
