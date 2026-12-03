"""`hm_unlearned` discovery: may a Pokémon use an HM's field move it has not learned (D-320)?

Run only through ``nuz discover <rom> --only hm_unlearned`` on a test run, from the overworld, with an HM (an item
teaching a field move) in the bag and a party Pokémon that can learn that move (extracted learnsets.json `tm`) but does
not know it. Opens that Pokémon's party submenu, reads its entries (named from the ROM, D-299), backs out with B.
Records ``mechanics.field_moves.unlearned_hm_use``: true when the move is listed, false when not.
"""
from __future__ import annotations

from pipeline.exec.fly import FIELD_MOVE_NAMES, _plain
from pipeline.exec.menus import MenuDriver, MenuError
from pipeline.rom.discover.core import Found
from pipeline.rom.field_moves import field_moves
from pipeline.state.bag import read_bag
from pipeline.state.reader import read_state

KEY = "unlearned_hm_use"


def step_hm_unlearned(c, out: Found, profile, rom, items: dict | None, learnsets: dict | None):
    def pending(why: str):
        out.pending[KEY] = why
        return ("pending", why)

    if profile is None or rom is None or not items or not learnsets:
        return pending("needs the profile, the ROM and extracted items.json and learnsets.json (nuz extract); "
                       "pressed nothing")
    st = read_state(c, profile)
    if st.mode != "overworld":
        return pending(f"start on the overworld (mode {st.mode}); pressed nothing")
    items = {int(k): v for k, v in items.items()}
    bag = read_bag(c, profile, items)
    held = {e["id"] for rows in bag.values() if isinstance(rows, list) for e in rows if e["qty"] > 0}
    hms = [r for i, r in items.items() if i in held and _plain(r.get("tm_move_name")) in FIELD_MOVE_NAMES]
    pick = next(((slot, m, r) for slot, m in enumerate(st.party) for r in hms
                 if hasattr(m, "personality") and not m.is_egg and r.get("tm_move") not in m.moves
                 and r.get("tm_move") in (learnsets.get(str(m.species)) or {}).get("tm", [])), None)
    if pick is None:
        return pending("no party Pokémon can learn (without knowing) the move of an HM in the bag: bring one "
                       "and that HM; pressed nothing")
    slot, mon, hm = pick
    move = hm["tm_move_name"]
    d = MenuDriver(c, profile, rom)
    try:
        d.check()
        d.open_party()
        d.open_submenu(slot)
        texts = d.entries("party_submenu")
    except MenuError as e:
        d.back_to_overworld()
        return pending(f"{e.reason}: {e.hint}")
    closed = d.back_to_overworld()
    if "<field move>" in texts and _plain(move) not in map(_plain, texts):
        return pending(f"{mon.nickname}'s menu {texts} has unnamed field-move entries: cannot tell whether {move} is "
                       "one (sFieldMoves not found in the ROM)")
    listed = _plain(move) in map(_plain, texts)
    fm = field_moves(profile)
    out.mechanics["field_moves"] = {**fm, KEY: listed, "evidence": {**(fm.get("evidence") or {}), KEY: (
        f"discover hm_unlearned: {mon.nickname} (species {mon.species}) can learn {move} (learnsets.json tm), does "
        f"not know it, {hm['name']} in the bag; its party submenu {texts} "
        f"{'lists' if listed else 'does not list'} {move}")}}
    out.pending.pop(KEY, None)
    if not closed:
        out.pending["hm_unlearned.menus"] = "the menus did not close with B: close them by hand"
    return True
