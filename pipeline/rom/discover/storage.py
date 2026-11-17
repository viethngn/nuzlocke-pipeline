"""``storage`` step: the PC storage pointer and its box geometry, from RAM reads only (no buttons, no asking).

``gPokemonStoragePtr`` (IWRAM) is found by structure, not by address: an IWRAM word pointing at
a ``PokemonStorage`` whose box names (a run of game-text entries) sit where
``boxes_off + boxes * per_box * mon_size`` says, with ``currentBox`` below the box count.
"""

from __future__ import annotations

from pipeline.emu.client import EmuClient
from pipeline.rom.discover.core import EWRAM_IWRAM, Found, snapshot
from pipeline.state.storage import find_storage

STORAGE_PENDING = "gPokemonStoragePtr"


def step_storage(c: EmuClient, out: Found, layout: str = "expansion") -> bool:
    sb2 = out.symbols.get("gSaveBlock2Ptr")
    prior = sb2.addr + 4 if sb2 else None       # pokeemerald declares gPokemonStoragePtr after gSaveBlock2Ptr
    cands = find_storage(snapshot(c, EWRAM_IWRAM), layout, prior=prior)
    if not cands:
        out.pending[STORAGE_PENDING] = "no IWRAM pointer to a PokemonStorage whose box names are game text"
        return False
    best = cands[0]
    tied = [x for x in cands if x["rank"] == best["rank"]]
    if len(tied) > 1:
        out.pending[STORAGE_PENDING] = (f"{len(tied)} equally plausible candidates ("
                                        + ", ".join(f"0x{x['ptr_addr']:08X}: {x['boxes']}x{x['per_box']}x{x['mon_size']}"
                                                    for x in tied[:4]) + ")")
        return False
    if best["bad_slots"]:
        out.pending[STORAGE_PENDING] = (f"best candidate 0x{best['ptr_addr']:08X} has {best['bad_slots']} "
                                        f"non-empty slots failing their checksum")
        return False
    out.pending.pop(STORAGE_PENDING, None)
    out.add(STORAGE_PENDING, best["ptr_addr"], 4, *best["evidence"][:1])
    out.layouts["Storage"] = {k: best[k] for k in ("boxes", "per_box", "mon_size", "boxes_off", "names_off")}
    out.layouts["Storage"]["evidence"] = best["evidence"]
    return True
