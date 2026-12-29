"""RunLedger: the run's Nuzlocke state as a fold over events.jsonl (never stored separately)."""
from __future__ import annotations

from typing import Callable, Iterable

SHED_BIT = 1 << 32      # personality is a u32: the Shedinja copy's id sits above every real personality
RUN_OVER = "the run has ended (lost); no further play"
UNUSABLE_GIFT = ("{} is an unusable gift (D-177): box it now with pc_deposit; while it is in the party a battle can "
                 "send it out at its start (a double battle sends out two), and when the rest faint the game sends it "
                 "out: a white-out under the run's white-out rule (D-206). In a wild battle answer no at \"Use next "
                 "POKeMON?\" and flee")

EXEMPT_CATCH = UNUSABLE_GIFT.replace("an unusable gift (D-177)", "an exempt catch (rules.yaml exempt_maps, D-330)")


def mon_key(personality, species, shed=frozenset()) -> int | None:
    """The id of an owned Pokémon. CreateShedinja (evolution_scene.c) makes Shedinja as a CopyMon of the evolving
    Nincada, so Ninjask and Shedinja share a personality: a species in `shed` (an EVO_LEVEL_SHEDINJA target) gets
    the personality plus SHED_BIT. A normal evolution never makes a `shed` species, so it keeps its id."""
    if personality is None:
        return None
    return personality | SHED_BIT if species in shed else personality


class RunLedger:
    def __init__(self, area_of_map: dict | Callable | None = None, families: dict[int, int] | None = None,
                 shed: frozenset = frozenset(), shiny_clause: bool = True):
        self.shiny_clause = shiny_clause             # rules.yaml's: a shiny gift uses no area and is always usable
        self.area_of_map = area_of_map or {}
        self.families = families or {}
        self.shed = shed                             # species ids that are Shedinja-type copies (mon_key)
        self.areas_used: dict[str, str] = {}        # area key -> event id that used it
        self.families_caught: set[int] = set()
        self.party_mons: dict[int, dict] = {}        # mon_key -> {species, family, nickname, level}
        self.dead: dict[int, str] = {}               # mon_key -> death event id
        # mon_key -> its faint event id, until the death is written
        self.faints: dict[int, str] = {}
        self.faint_data: dict[int, dict] = {}        # mon_key -> that faint event's data (the hit): the death's cause
        self.last_battle: dict = {}                  # kind and trainer of the latest battle_start, kept past its end
        self.nicknames: set[str] = set()
        self.unnamed: dict[int, int | None] = {}     # mon_key -> species: a nickname_missing note no nickname cleared yet
        self.unusable: set[int] = set()              # mon_keys of gifts that came after their area was used (D-177)
        self.exempt: set[int] = set()                # mon_keys caught on an exempt map (D-330): also in `unusable`
        self.fielded: set[int] = set()               # unusable gifts a battle sent out at its start (D-209): box them
        self.catch_unread: dict | None = None        # the latest catch's data and id while its personality is unread
        self.temporary: set[int] = set()             # mon_keys of a party a script lent (temporary_party): never ours
        self.boxed: set[int] = set()                 # mon_keys the log put in a PC box (deposited, caught or given there)
        self._enc_area: dict[str, str | None] = {}   # encounter event id -> its area key
        self.run_over = False
        self.run_status: str | None = None
        self.run_ended: str | None = None
        self.balls_received: str | None = None       # event id that first showed the run owns Poké Balls
        self.badges = 0
        self.starter: int | None = None              # species id of the `why: starter` gift
        self.battle_open = False                     # a battle_start with no battle_end yet
        self._start_party: list = []                 # the personalities in the latest battle_start's party, by slot
        self.fought: set | None = None               # personalities that may have been out in the latest battle; None: not known
        self.battle_starts = 0                       # battle_start events of any kind: a new one is a new battle
        self.recoveries = 0                          # `nuz recover` loads: a battle open before one is over
        self.open_start: str | None = None           # id of the open battle's battle_start
        self._enc_linked: set[str] = set()           # encounter ids that carry their battle_start (this log shape)
        self._catch_calls: int | None = None         # an old-shape unread catch: goal_end events since it
        self.battle_kind: str | None = None          # kind of the battle in progress
        self.open_encounter: dict | None = None      # the encounter event's data plus its id
        self._trainer: str | None = None             # the trainer text of the battle in progress
        self._lead: int | None = None                # the lead species of the battle in progress (None: unread)
        # (badges, trainer text or None, outcome, lead species or None) of each trainer battle's end: the evidence
        # past the last badge
        self.trainer_battles: list[tuple[int, str | None, str | None, int | None]] = []
        self.trainer_begun: list[dict] = []          # the logged trainer identity and pre-entry party for each start
        self._battle_faints: list[dict] = []         # faint events of the latest battle
        # the latest battle_end and the judgement it may still lack: {end, encounter, faints, whiteout}
        self.tail: dict | None = None

    @classmethod
    def from_events(cls, events: Iterable[dict], area_of_map=None, families=None, shed=frozenset(),
                    shiny_clause=True) -> "RunLedger":
        led = cls(area_of_map, families, shed, shiny_clause)
        for e in events:
            led.apply(e)
        return led

    @property
    def open_trainer(self) -> dict | None:
        if self.battle_open and self.battle_kind == "trainer" and self.trainer_begun:
            return self.trainer_begun[-1]
        return None

    @property
    def run_over_message(self) -> str | None:
        if not self.run_over:
            return None
        if self.run_status == "abandoned":
            return f"the run has ended ({self.run_status}); no further play"
        return RUN_OVER

    def key(self, m) -> int | None:
        """mon_key of a party/box mon or of an event's data (old events with no species fold to the personality)."""
        if isinstance(m, dict):
            return mon_key(m.get("personality"), m.get("species"), self.shed)
        return mon_key(getattr(m, "personality", None), getattr(m, "species", None), self.shed)

    def apply(self, ev: dict) -> None:
        t, d = ev.get("type"), ev.get("data") or {}
        if t == "recovery":
            self.recoveries += 1
        elif t == "battle_start":
            self.battle_starts += 1
            self.open_start = ev.get("id")
            self.battle_open = True
            self.battle_kind = d.get("kind")
            self._trainer = d.get("trainer")
            self.last_battle = {"kind": d.get("kind"), "trainer": d.get("trainer"),
                                **{k: d[k] for k in ("late", "began_in") if d.get(k)}}
            opp = d.get("opponent") or []
            self._lead = opp[0].get("species") if opp and isinstance(opp[0], dict) else None
            self._battle_faints, self.tail = [], None
            up = [m["personality"] for m in d.get("party") or [] if isinstance(m, dict) and m.get("hp")
                  and m.get("personality") is not None]
            self.fought = set(up[:2]) if up and not d.get("late") else None      # the lead, and a double's second
            self._start_party = [m.get("personality") if isinstance(m, dict) else None for m in d.get("party") or []]
            if self.battle_kind == "trainer":
                evidence = {k: d[k] for k in ("trainer", "trainer_id", "trainers", "party", "party_unreadable", "late")
                            if k in d}
                self.trainer_begun.append({**evidence, "badges": self.badges, "battle_start": self.open_start,
                                           "lead": self._lead})
        elif t == "turn" and self.fought is not None:
            out = {d.get("active"), *(d.get("actives") or {}).values()} - {None}
            act = d.get("action") if isinstance(d.get("action"), dict) else {}
            # the one sent out may be off the field again (Roar): its slot in the party the battle began with
            slots = [o["switch"] for o in (act, *(act.get("orders") or [])) if isinstance(o, dict) and "switch" in o]
            sent = {self._start_party[i] if type(i) is int and 0 <= i < len(self._start_party) else None for i in slots}
            self.fought = None if slots and not out or None in sent else self.fought | out | sent
        elif t == "rule_note" and d.get("note") == "catch_unread_closed" and self.catch_unread is not None \
                and self.catch_unread.get("id") == d.get("catch"):
            self.catch_unread = None
        elif t == "battle_info" and self.battle_open and d.get("trainer") and d.get("battle_start") in (None, self.open_start):
            self._trainer = d["trainer"]
            self.last_battle["trainer"] = d["trainer"]
            if (battle := self.open_trainer) is not None:
                battle.update({k: d[k] for k in ("trainer", "trainer_id", "trainers") if k in d})
        elif t == "battle_end":
            if (battle := self.open_trainer) is not None:
                battle.update(outcome=d.get("outcome"), battle_end=ev.get("id"))
                self.trainer_battles.append((self.badges, self._trainer, d.get("outcome"), self._lead))
            self.tail = {"end": ev, "encounter": self.open_encounter, "faints": list(self._battle_faints),
                         "whiteout": False}
            self.battle_open = False
            self.open_start = None
            self.battle_kind = None
            self.open_encounter = None
        elif t == "encounter":
            self._enc_area[ev.get("id")] = d.get("area_key")
            if "battle_start" in d:
                self._enc_linked.add(ev.get("id"))
            # the rules judge after all of a call's events: in the log a grind's earlier battle's encounter may follow
            # the next battle's start, and it never touches that open battle (old logs carry no battle_start)
            if d.get("battle_start") in (None, self.open_start):
                self.open_encounter = {**d, "id": ev.get("id")}
                self.battle_kind = "wild"
            if d.get("uses_area") and d.get("area_key"):
                self.areas_used[d["area_key"]] = ev.get("id")
        elif t == "encounter_end":
            if (self.open_encounter or {}).get("id") == d.get("encounter"):
                self.open_encounter = None
                self.battle_kind = None
            if self.tail and (self.tail["encounter"] or {}).get("id") == d.get("encounter"):
                self.tail["encounter"] = None
        elif t == "whiteout":
            if self.tail:
                self.tail["whiteout"] = True
        elif t == "balls_received":
            self.balls_received = self.balls_received or ev.get("id")
        elif t == "catch":
            self.balls_received = self.balls_received or ev.get("id")     # a catch proves a ball was owned
            self._owned(d, "catch", self._enc_area.get(d.get("encounter")))
            if d.get("exempt") and d.get("personality") is not None:
                self._exempt(self.key(d))
            if d.get("in_party") is False:
                self.boxed.add(self.key(d))
            self.catch_unread = {**d, "id": ev.get("id")} if d.get("personality") is None else None
            # a log from before catch_unread_closed: the window closes by its old rule, the catch's call and the next
            self._catch_calls = 0 if self.catch_unread and d.get("encounter") not in self._enc_linked else None
        elif t == "goal_end" and self.catch_unread is not None and self._catch_calls is not None:
            self._catch_calls += 1
            if self._catch_calls >= 2:
                self.catch_unread, self._catch_calls = None, None
        elif t == "nickname":
            p = self.key(d)
            if d.get("name"):
                self.nicknames.add(d["name"])
            if p is not None:
                self.party_mons.setdefault(p, {})["nickname"] = d.get("name")
                self.unnamed.pop(p, None)
        elif t == "rule_note" and d.get("note") == "nickname_missing" and self.key(d) is not None:
            self.unnamed[self.key(d)] = d.get("species")
        elif t == "rule_note" and d.get("note") in ("catch_named_in_box", "catch_seen_in_party") \
                and self.catch_unread is not None:
            c, self.catch_unread = self.catch_unread, None
            if d.get("note") == "catch_named_in_box":
                self.boxed.add(self.key(d))
            self._owned({**c, "personality": d.get("personality"), "nickname": d.get("name")}, "catch",
                        self._enc_area.get(c.get("encounter")))
            if c.get("exempt") and self.key(d) is not None:
                self._exempt(self.key(d))
        elif t == "rule_note" and d.get("note") == "unusable_fielded" and self.key(d) is not None:
            self.fielded.add(self.key(d))
        elif t == "rule_note" and d.get("note") == "temporary_party":
            self.temporary |= {self.key(x) for x in d.get("added") or []}
        elif t == "evolution" and d.get("decision") != "cancel" and isinstance(d.get("to"), str) \
                and str((m := self.party_mons.get(self.key(d)) or {}).get("nickname") or "").casefold() \
                == str(d.get("from") or "").casefold() != "":
            m["nickname"] = d["to"]     # the game renames one that carries its species name (as the cast folds it)
        elif t == "hatch" and self.key(d) in self.party_mons:   # the gift record (where the Egg came from) stays
            self.party_mons[self.key(d)]["egg"] = False
        elif t == "gift":
            self._owned(d, "gift", d.get("area_key"))
            if d.get("where") == "box":
                self.boxed.add(self.key(d))
            if d.get("egg") and self.key(d) in self.party_mons:
                self.party_mons[self.key(d)]["egg"] = True
            if d.get("why") == "starter" and self.starter is None:
                self.starter = d.get("species")
            if self.shiny_clause and d.get("shiny"):
                return      # an older log judged a shiny gift like any other (counts, usable false): the clause decides
            if d.get("counts") and d.get("area_key"):
                self.areas_used[d["area_key"]] = ev.get("id")
            if d.get("usable") is False and self.key(d) is not None:
                self.unusable.add(self.key(d))
        elif t in ("pc_deposit", "pc_withdraw"):
            (self.boxed.add if t == "pc_deposit" else self.boxed.discard)(self.key(d))
        elif t == "faint":
            if d.get("personality") is not None:
                k = mon_key(d["personality"], (d.get("target") or {}).get("species_id"), self.shed)
                self.faints[k], self.faint_data[k] = ev.get("id"), d
                self._battle_faints.append(ev)
        elif t == "death":
            self.dead[self.key(d)] = ev.get("id")
            self.faints.pop(self.key(d), None)
            self.faint_data.pop(self.key(d), None)
        elif t == "badge":
            self.badges = max(self.badges, int(d.get("badge") or 0))
        elif t == "run_end" and not self.run_over and self.run_status != "won":
            # a win settles the run but locks nothing: post-game play goes on (a later loss is only noted)
            self.run_status = d.get("status") or "lost"
            self.run_ended = d.get("ended") or ev.get("t")
            self.run_over = self.run_status != "won"

    def _exempt(self, k: int) -> None:
        """D-330: a catch on an exempt map is kept, named and never fielded, as an unusable gift (D-177)."""
        self.exempt.add(k)
        self.unusable.add(k)

    def _owned(self, d: dict, via: str | None = None, area_key: str | None = None) -> None:
        fam = d.get("family")
        if fam is None and d.get("species") is not None:
            fam = self.families.get(d["species"])
        if fam is not None and not d.get("exempt"):      # an exempt catch (D-330) is no dupe for later encounters
            self.families_caught.add(fam)
        if d.get("personality") is not None:
            k = self.key(d)
            # an older log may name the mon before its catch: a catch/gift with no name never erases a known one
            nick = d.get("nickname") or (self.party_mons.get(k) or {}).get("nickname")
            self.party_mons[k] = {**{f: d.get(f) for f in ("species", "family", "level")}, "nickname": nick,
                                  "via": via, "area_key": area_key}
        if d.get("nickname"):
            self.nicknames.add(d["nickname"])

    def summary(self) -> dict:
        oe = self.open_encounter
        return {"areas_used": len(self.areas_used), "families_caught": len(self.families_caught),
                "dead": [(m := self.party_mons.get(p) or {}).get("nickname") or f"species {m.get('species')}" for p in self.dead],
                "open_encounter": None if not oe else {"verdict": oe.get("verdict"), "species": oe.get("species")},
                "run_over": self.run_over,
                **({"unnamed": sorted(self.unnamed.values(), key=str)} if self.unnamed else {})}
