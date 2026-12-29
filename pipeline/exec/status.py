"""A party member's status condition, its cure and what its ability does with it: shared by grind's status stop and
the heal hint of heal_at_center. The tools state the facts; whether to cure is the player's call."""
from __future__ import annotations

from pipeline.battle.state import decode_status

# decode_status name -> (how the hint says it, the items.json cure word, drains HP)
BAD_STATUS = {"psn": ("poisoned", "poison", True), "tox": ("badly poisoned", "poison", True),
              "brn": ("burned", "burn", True), "frb": ("frostbitten", "freeze", True),
              "slp": ("asleep", "sleep", False), "frz": ("frozen", "freeze", False), "par": ("paralyzed", "paralysis", False)}
CANNOT_ACT = ("slp", "frz")
_ANY = tuple(BAD_STATUS)
_POISON = ("psn", "tox")
# shortcut: the ROM's ability table has names only (pipeline.rom.tables.Ability), so the status-interacting abilities
# the battle code models get one hand-written factual line each; replace with the ROM's ability description text once
# abilities' descriptions are extracted. normalized name -> (the statuses it acts on, what it does)
ABILITY_STATUS = {
    "poisonheal": (_POISON, "Poison Heal: heals 1/8 of its max HP each turn in battle while poisoned, instead of losing HP"),
    "magicguard": (("psn", "tox", "brn", "frb"), "Magic Guard: takes no HP loss from the status (only direct attacks hurt it)"),
    "guts": (_ANY, "Guts: Attack x1.5 while it has a status (a burn does not halve it)"),
    "quickfeet": (_ANY, "Quick Feet: Speed x1.5 while it has a status (paralysis does not cut it)"),
    "marvelscale": (_ANY, "Marvel Scale: Defense x1.5 while it has a status"),
    "toxicboost": (_POISON, "Toxic Boost: its physical moves x1.5 power while poisoned"),
    "flareboost": (("brn",), "Flare Boost: its special moves x1.5 power while burned"),
    "shedskin": (_ANY, "Shed Skin: a 30% chance at each turn's end in battle to cure its own status"),
    "naturalcure": (_ANY, "Natural Cure: its status is cured when it switches out"),
    "earlybird": (("slp",), "Early Bird: wakes up twice as fast"),
}
_NO_DRAIN = {"poisonheal", "magicguard"}


def status_name(m) -> str | None:
    """``m``'s status as a decode_status name (psn, slp, ...), None when it has none."""
    name = decode_status(getattr(m, "status", 0) or 0)["name"]
    return name if name in BAD_STATUS else None


def status_word(m) -> str | None:
    """``m``'s status in plain words (poisoned, asleep, ...), None when it has none."""
    name = status_name(m)
    return BAD_STATUS[name][0] if name else None


class StatusMixin:
    """Expects Executor's battle (tables), _item_table and _bag_qty."""

    def _ability(self, m) -> str | None:
        if name := getattr(m, "ability_name", None):
            return name
        try:
            t = self.battle.tables
            ab = t.species(m.species).abilities[m.ability_slot]
            return t.ability(ab).name if ab else None
        except Exception:  # noqa: BLE001 - unread: no ability clause
            return None

    def _ability_clause(self, m, name: str) -> str | None:
        """One factual line on what ``m``'s ability does with status ``name``; None when it does nothing with it (or is
        unread). A status that drains HP says so unless the ability stops the drain."""
        ab = "".join(c for c in (self._ability(m) or "").lower() if c.isalnum())
        acts, fact = ABILITY_STATUS.get(ab, ((), ""))
        if name not in acts:
            return None
        if BAD_STATUS[name][2] and ab not in _NO_DRAIN:
            fact += f"; the {BAD_STATUS[name][1] if name != 'frb' else 'frostbite'} still costs HP each turn"
        return fact

    def _status_facts(self, m, name: str) -> str:
        """``m``'s status in words with its ability clause: 'poisoned (Poison Heal: ...)'."""
        clause = self._ability_clause(m, name)
        return BAD_STATUS[name][0] + (f" ({clause})" if clause else "")

    def _status_cure(self, name: str) -> str:
        """How to cure status ``name``: the narrowest cure in the bag (an Antidote before a Full Heal), else the Center
        or the narrowest cure a Mart sells (items.json effect.cure and sources)."""
        cure = BAD_STATUS[name][1]
        try:
            cures = [v for v in (self._item_table() or {}).values() if cure in ((v.get("effect") or {}).get("cure") or [])]
            rec = min((v for v in cures if self._bag_qty(v) > 0), key=lambda v: len(v["effect"]["cure"]), default=None)
        except Exception:  # noqa: BLE001 - an unread bag: the Center still works
            cures, rec = [], None
        if rec:
            return f"use_item {rec['name']} (in the bag) or heal at a Pokémon Center"
        shop = min((v for v in cures if any(s.get("type") == "shop" for s in v.get("sources") or [])),
                   key=lambda v: len(v["effect"]["cure"]), default=None)
        return "no cure in the bag: heal at a Pokémon Center (it cures status)" + (f" or buy {shop['name']} at a Mart" if shop else "")
