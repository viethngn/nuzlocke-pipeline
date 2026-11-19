"""A party member's status condition and its cure: shared by grind's status stop and the heal hint of heal_at_center."""
from __future__ import annotations

from pipeline.battle.state import decode_status

# decode_status name -> (how the hint says it, the items.json cure word, drains HP)
BAD_STATUS = {"psn": ("poisoned", "poison", True), "tox": ("badly poisoned", "poison", True),
              "brn": ("burned", "burn", True), "frb": ("frostbitten", "freeze", True),
              "slp": ("asleep", "sleep", False), "frz": ("frozen", "freeze", False), "par": ("paralyzed", "paralysis", False)}


def status_word(m) -> str | None:
    """``m``'s status in plain words (poisoned, asleep, ...), None when it has none."""
    name = decode_status(getattr(m, "status", 0) or 0)["name"]
    return BAD_STATUS[name][0] if name in BAD_STATUS else None


class StatusMixin:
    """Expects Executor's battle (tables), _item_table and _bag_qty."""

    def _ability(self, m) -> str | None:
        try:
            t = self.battle.tables
            ab = t.species(m.species).abilities[m.ability_slot]
            return t.ability(ab).name if ab else None
        except Exception:  # noqa: BLE001 - unread: never taken as harmless
            return None

    def _bad_status(self, m) -> str | None:
        """``m``'s status when it drains HP or stops it acting reliably, unless its ability makes it harmless
        (Poison Heal on poison; Magic Guard on poison, burn, frostbite). Other abilities are not modelled (Guts:
        the burn still drains)."""
        name = decode_status(getattr(m, "status", 0) or 0)["name"]
        if name not in BAD_STATUS:
            return None
        ab = "".join(c for c in (self._ability(m) or "").lower() if c.isalnum())
        if (ab == "poisonheal" and name in ("psn", "tox")) or (ab == "magicguard" and BAD_STATUS[name][2]):
            return None
        return name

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
