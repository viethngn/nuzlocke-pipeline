"""Double and partner battles on `BattleActor`: read-only views (get_state's battle block, battle_preview).

Taken only when the battle screen reads the double bit; single battles never reach this code.
"""

from __future__ import annotations

from dataclasses import replace

from pipeline.battle.field_screen import FieldScreen, read_field_screen
from pipeline.battle.preview_doubles import doubles_preview
from pipeline.battle.screen import prompt_kind
from pipeline.battle.seats import PARTNER_SLOTS, POSITIONS
from pipeline.battle.state import FieldState, read_field
from pipeline.state.pokemon import Mon


class DoublesMixin:
    _format = None      # the format of the battle in progress (set by the doubles turn, reset at its end)

    def _field(self) -> FieldState | None:
        return read_field(self.client, self.profile, self.tables, was_in_battle=True)

    def _fscreen(self) -> FieldScreen:
        return read_field_screen(self.client, self.profile)

    def _screens(self) -> set[str]:
        """The target screens this ROM's profile can drive (a move opening another one is refused)."""
        s, sigs = self.profile.symbols, self.profile.battle_signatures
        wide = all((s.get(k) is not None and s[k].size >= 4) for k in ("gActionSelectionCursor",
                                                                          "gMoveSelectionCursor"))
        tcur = s.get("gMultiUsePlayerCursor")
        out = {"picker"} if wide and sigs.get("target_picker") is not None and tcur and tcur.evidence else set()
        return out | {k for k in ("show_targets", "show_field") if sigs.get(k) is not None}

    def _partner_slots(self, fs: FieldState) -> set[int]:
        """In a partner battle: the partner slots holding a Pokemon the run does not own (all of them, no ledger)."""
        if fs.format != "partner":
            return set()
        party = self._party()
        slots = {s for s in PARTNER_SLOTS if s < len(party) and party[s] is not None}
        try:
            led = self.run_ledger() if self.run_ledger else None
        except Exception:  # noqa: BLE001 - an unreadable run log: the slots alone
            led = None
        if led is None:
            return slots
        return {s for s in slots if led.key(party[s]) not in led.party_mons}

    def _field_bench(self, fs: FieldState) -> list[tuple[int, Mon]]:
        """[(slot, Mon)] living, not an Egg, not on the field, not the partner's."""
        out_now = {fs.battlers[b].personality for b in (0, 2) if fs.battlers[b] is not None}
        partner = self._partner_slots(fs)
        return [(i, m) for i, m in enumerate(self._party())
                if m is not None and m.hp > 0 and not m.is_egg and m.personality not in out_now and i not in partner]

    def _doubles_block(self, scr) -> dict:
        """get_state's battle block in a double battle: {phase, format, chooser, battlers, prompt_kind?}."""
        fscr = self._fscreen()
        fs = self._field()
        out = {"phase": fscr.phase, "format": fscr.format,
               "chooser": POSITIONS[fscr.chooser] if fscr.chooser is not None else None,
               "battlers": fs.rows() if fs is not None else []}
        if fscr.phase == "prompt":
            out["prompt_kind"] = prompt_kind(fscr.text)
        return out

    def _doubles_preview_of(self, fs: FieldState, fscr: FieldScreen) -> dict:
        battlers, evs = list(fs.battlers), {}
        for b in (0, 2):        # the partner's mons are in gPlayerParty too: same facts for them
            if battlers[b] is not None:
                battlers[b], e = self._party_facts(battlers[b])
                if e is not None:
                    evs[b] = e
        fs = replace(fs, battlers=battlers)
        out = doubles_preview(fs, self.tables, self.calc, screens=self._screens(), bench=self._field_bench(fs),
                              evs=evs, partner_slots=self._partner_slots(fs))
        out["phase"] = fscr.phase
        return out
