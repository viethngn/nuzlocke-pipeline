"""party_order, give_item, take_item: party management through the field menus (pipeline.exec.menus).

Each goal refuses before any press when it cannot work (bad slot, unknown or missing item, nothing held), drives
the menus by decoded entry text, checks the result in RAM (the party's personality order, the Pokémon's held
item) and ends back in the overworld. Menu errors stop the goal, B out, and come back as failed/interrupted with
the reason; a prompt is answered only when its text names the items involved.
"""
from __future__ import annotations

import difflib
import re
from collections import Counter

from pipeline.battle.learn import calibrate_cursor, learn_discovered
from pipeline.battle.screen import flat, read_screen
from pipeline.battle.texts import load_texts
from pipeline.exec.dialogue import MAX_PRESSES
from pipeline.exec.fishing import RODS
from pipeline.exec.menus import BRIDGE_ERRORS, POLL_FRAMES, MenuDriver, MenuError
from pipeline.emu.client import KeyPress
from pipeline.exec.result import goal_result
from pipeline.exec.travel import BIKE_UNVERIFIED, MACH_BIKE
from pipeline.rom.profile import ProfileError

LEARN_WORDS = ("delete a move", "make room for", "trying to learn", "stop learning", "wants to learn", "should a move be deleted",
               "already knows four", "should be forgotten", "stop trying")
SWAP_WORDS = ("swap", "switch the two", "already holding", "would you like", "make it hold")
ASK_WORDS = ("should a move be deleted", "make room for")   # the TM/level-up question; a tutor's or relearner's
LEARN_TEXTS = ("poof", "forgot", "learned", "1, 2")  # post-forget lines: "1, 2 and... Poof!", "forgot X", "learned Y"
SCENE_LEARN_WORDS = ("trying to learn", "delete a move", "make room", "stop learning", "can't learn more", "already knows four")
SCENE_LEARN_KEYS = ("trying_to_learn", "delete_a_move", "stop_learning")   # the same pages in the ROM's own words
FINISH_POLLS = 40
PARTY_USES, BAG_MENU_USE = (1, 5), 4   # ItemInfo.type (items.h ITEM_USE_*): PARTY_MENU, PARTY_MENU_MOVES; BAG_MENU
PP_UPS_MAX = 3       # a move's ppBonuses are two bits
NOT_CLOSED = "The menu did not close with B: close it by hand, then check `team` and `bag`."
PAGE_BREAKS = (0xFA, 0xFB)   # \l and \p in the game's text: the printer waits for a press
PAGE_FRAMES = 360   # one message page at slow text: ~45 chars x 8 frames
SCENE_HINTS = {
    "evolution_learn_move": "the evolution scene asks to learn a move (`packet`, `move`); nothing was pressed on the "
                            "question. Call learn_move(slot 0-3, reason) or learn_move(None, reason): it answers inside "
                            "the scene and closes the menus.",
    "evolution_learn_refused": "the evolution scene shows its learn-move texts but they could not be taken over for "
                               "learn_move (`actor` says why); nothing was pressed on its question. Call ask_user.",
    "evolution_scene_text": "the evolution scene shows a text this tool does not know; nothing was pressed on it. Call ask_user.",
    "scene_unreadable": "a scene is open but the battle text buffer (gDisplayedStringBattle) is not discovered, so its pages "
                        "cannot be told apart; nothing was pressed on it. Call ask_user.",
}


def _pers(state) -> list:
    return [getattr(m, "personality", None) for m in state.party]


class ItemsMixin:
    """Expects Executor's client, profile, rom, _state()."""

    _items_cache: dict | None = None
    _menus_cache: MenuDriver | None = None
    _learn_allow_evo: bool = True       # the allow_evolution of the use_item whose learn question is open
    _row: tuple | None = None           # (item id, slot, personality) of a counted use that left the party screen open for the next
    _tm_pending: dict | None = None     # {"item", "item_id", "qty_before", "move"}: the TM/HM whose learn question is open

    @property
    def menus(self) -> MenuDriver:
        if self._menus_cache is None:
            self._menus_cache = MenuDriver(self.client, self.profile, self.rom)
        return self._menus_cache

    def _item_table(self) -> dict[int, dict]:
        if self._items_cache is None:
            from pipeline import paths
            from pipeline.nuzlocke.lookups import Extracted

            self._items_cache = Extracted(paths.rom_dir(self.profile.rom_id) / "extracted").items
        return self._items_cache

    def _find_item(self, name: str, have=None) -> tuple[dict | None, list[str]]:
        """(the item's record, []) or (None, close names). Of two items with one name: the one in the bag, or the one
        `have(ids)` ({id: how much}) picks (bag.pick_id)."""
        from pipeline.state.bag import bag_counts, pick_id
        by: dict[str, list[int]] = {}
        for i, v in self._item_table().items():
            if v.get("name"):
                by.setdefault(v["name"].lower(), []).append(i)
        ids = by.get((name or "").lower())      # exact, as the rules engine and RomTables.item_id match: the MCP boundary turns a typed name into this one first
        if not ids:
            return None, difflib.get_close_matches((name or "").lower(), list(by), n=3)
        iid = ids[0] if len(ids) == 1 else pick_id(ids, have(ids) if have else bag_counts(self._read_bag()) or {})
        return self._item_table()[iid], []

    def _read_bag(self):
        from pipeline.state.bag import read_bag
        return read_bag(self.client, self.profile, self._item_table())

    # -- shared plumbing ---------------------------------------------------------------------
    def _goal_run(self, d: MenuDriver, goal: dict, s, body, *, reach=None, failed=("bad_slot",), opens="menus open",
                  noun="the menu", held: list | None = None, in_menu: bool = False, **extra) -> dict:
        """The one runner of every field-menu goal (menus, mart, PC): refuse outside the overworld, clear stale evolution
        answers, ``reach(s, res)`` (None when there), ``body(d, res)``; a MenuError or bridge error B's out and is a result.
        ``held`` names a Pokémon the goal took out of a box and has not placed yet (the PC's cursor hand). ``in_menu``: the
        goal goes on in the menu the last one left open (_row_open), and an error closes it even before a press."""
        shop = getattr(self, "mart_driver", d)       # the B's of _close_shop are this driver's
        pressed = lambda: sum(x.presses for x in {d, shop})  # noqa: E731
        presses0, all0 = d.presses, pressed()
        held = held if held is not None else []
        shut, closing = None, False

        def shut_again():
            nonlocal shut
            # no B yet: the open screen may be no shop, and _close_shop presses only on one
            shut = shop.back_to_overworld() if pressed() > all0 else self._close_shop(self._state())
            return shut

        def res(status, reason, st=None, hint=None, **kw):
            if hint and extra.get("closed_shop"):     # a refusal's "nothing pressed" is about what came after that B
                hint = f"the open shop was closed with B first; then: {hint}"
            out = goal_result(status, goal, reason, pressed() - all0, st or s, hint)
            out.update(extra)
            out.update(kw)
            return out

        try:
            d.check()
            st = self._state()
            if st.mode != "overworld" and not (in_menu and st.mode == "unknown"):
                # a shop the player left open by hand is closed with B (odyssey-01-6, 06:56); else say what is open
                closing = hasattr(self, "_close_shop")
                shut = self._close_shop(st) if closing else None
                closing = False
                if shut:                             # the field can lock once more as the shop closes
                    d.wait(lambda: not self._locked(self._state()))
                st = self._state()
                if shut and st.mode == "overworld":
                    extra = {**extra, "closed_shop": True}
                    s = st                           # the caller's read still shows the shop: reach would refuse on it
                else:
                    st, what = self._not_walkable(st)[2:]
                    if shut is False and st.screen == "mart_list":    # its own note would say buy closes it
                        what = "its BUY list is still open: press_buttons B leaves it"
                    if shut is not None:
                        what = (f"the shop {'was closed' if shut else 'did not close'} with B; "
                                f"{what.replace('; nothing pressed', '')}")
                    return res("failed", "not_in_overworld", st, f"{opens} from the overworld only; {what}",
                               **({"closed_shop": True} if shut else {}))
            # a new goal from the overworld: no learn question or evolution scene is open, so a use_item's
            # allow_evolution and a battle's evolution scene are stale (cleared only here: a refused call keeps them)
            self._learn_allow_evo, self._tm_pending = True, None
            if self._battle is not None:
                self._battle._evo = None
            r = reach(s, res) if reach is not None else None
            if r is not None:
                return r
            return body(d, res)
        except MenuError as e:
            back = d.back_to_overworld() if in_menu or d.presses > presses0 else True
            st = self._state()
            ok = ("not_discovered", "entry_not_found", "not_in_overworld", *failed)
            hint = e.hint + ("" if back else f" (could not close {noun} with B: close it by hand)")
            if held:
                hint += f" A Pokémon ({held[0]}) may still be in the cursor's hand: check `pc` and the party."
            return res("failed" if e.reason in ok else "interrupted", e.reason, st, hint,
                       **({"menu": e.facts} if e.facts else {}))
        except BRIDGE_ERRORS as e:
            hand = f"; a Pokémon ({held[0]}) may still be in the cursor's hand: check `pc` and the party" if held else ""
            if closing:
                st, hint = shop.after_bridge_error(e, True, self._state, hand, back=shut_again)
                kw = {"closed_shop": True} if shut else {}
            else:
                kw, extra = {}, {**extra, "closed_shop": True} if shut else extra
                st, hint = d.after_bridge_error(e, in_menu or d.presses > presses0, self._state, hand)
            return res("interrupted", "bridge_error", st, hint, **kw)

    def _menu_run(self, goal: dict, s, body, **extra) -> dict:
        return self._goal_run(self.menus, goal, s, body, **extra)

    def _slot(self, s, slot: int):
        # ``slot`` is the executor's 1-based party slot (the game's screen); the MCP boundary converts the player's
        # index (counted from 0) to it, and every hint prints slot - 1
        if not isinstance(slot, int) or not 1 <= slot <= len(s.party):
            return None
        m = s.party[slot - 1]
        return m if hasattr(m, "personality") else None

    def _held(self, personality: int) -> int | None:
        for m in self._state().party:
            if getattr(m, "personality", None) == personality:
                return m.held_item
        return None

    def _in_submenu(self, d: MenuDriver, absent: str):
        def pred():
            try:
                return d.screen() == "party_submenu" and absent not in d.entries("party_submenu")
            except MenuError:
                return False
        return pred

    # -- party_order -------------------------------------------------------------------------
    def party_order(self, slot_a: int, slot_b: int) -> dict:
        goal = {"type": "party_order", "slot_a": slot_a, "slot_b": slot_b}
        s = self._state()
        n = len(s.party)
        if not (isinstance(slot_a, int) and isinstance(slot_b, int) and 1 <= slot_a <= n and 1 <= slot_b <= n):
            return goal_result("failed", goal, "bad_slot", 0, s, f"party slots count from 0: 0..{n - 1}")
        if slot_a == slot_b:
            return goal_result("failed", goal, "same_slot", 0, s, "pick two different slots")
        before = _pers(s)
        want = list(before)
        want[slot_a - 1], want[slot_b - 1] = want[slot_b - 1], want[slot_a - 1]

        def body(d, res):
            d.open_party()
            d.open_submenu(slot_a - 1)
            d.select_text("party_submenu", "SWITCH", lambda: d.screen() == "party_menu", "choose SWITCH")
            d.party_cursor_to(slot_b - 1, second=True)
            d.tap("A", 30)
            if not d.wait(lambda: _pers(self._state()) == want, 12):
                raise MenuError("menu_desync", "the party order did not change after confirming the swap")
            if not d.back_to_overworld():
                return res("failed", "not_closed", hint="swapped, but the menu did not close with B")
            after = _pers(self._state())
            if after != want:
                return res("failed", "order_mismatch", hint=f"expected {want}, read {after}")
            return res("done", "reordered", self._state(), reordered=True, **{"from": slot_a, "to": slot_b},
                       personalities=after)

        return self._menu_run(goal, s, body)

    # -- take_item ---------------------------------------------------------------------------
    def take_item(self, slot: int) -> dict:
        goal = {"type": "take_item", "slot": slot}
        s = self._state()
        mon = self._slot(s, slot)
        if mon is None:
            return goal_result("failed", goal, "bad_slot", 0, s, f"party slots count from 0: 0..{len(s.party) - 1}")
        if not mon.held_item:
            return goal_result("failed", goal, "holding_nothing", 0, s, f"{mon.nickname} holds no item; nothing pressed")
        items = self._item_table()
        held = mon.held_item
        name = (items.get(held) or {}).get("name") or f"item {held}"
        if name.endswith(" Mail"):
            return goal_result("failed", goal, "mail_unsupported", 0, s,
                               f"{mon.nickname} holds {name}: taking mail needs 5c-3b (nothing pressed)")

        def body(d, res):
            d.open_party()
            d.open_submenu(slot - 1)
            d.select_text("party_submenu", "ITEM", self._in_submenu(d, "SUMMARY"), "choose ITEM")
            d.select_text("party_submenu", "TAKE", lambda: True, "choose TAKE")
            if not d.wait(lambda: self._held(mon.personality) == 0, FINISH_POLLS // 4):
                raise MenuError("menu_desync", f"{mon.nickname} still holds {name} after TAKE")
            if not d.back_to_overworld():
                return res("failed", "not_closed", hint="took the item, but the menu did not close with B")
            if self._held(mon.personality) != 0:
                return res("failed", "not_taken", hint="the held item is still set")
            return res("done", "taken", self._state(), item_event={
                "type": "item_taken", "item": name, "item_id": held, "slot": slot, "personality": mon.personality})

        return self._menu_run(goal, s, body, item=name)

    # -- give_item ---------------------------------------------------------------------------
    def give_item(self, slot: int, item: str) -> dict:
        goal = {"type": "give_item", "slot": slot, "item": item}
        s = self._state()
        mon = self._slot(s, slot)
        if mon is None:
            return goal_result("failed", goal, "bad_slot", 0, s, f"party slots count from 0: 0..{len(s.party) - 1}")
        rec, near = self._find_item(item)
        if rec is None:
            return goal_result("failed", goal, "unknown_item", 0, s, f"no item {item!r}" + (f"; did you mean {near}" if near else ""))
        from pipeline.nuzlocke.lookups import holdable_info

        hold, basis = holdable_info(rec)
        if hold is False:
            reason = "mail_unsupported" if basis.startswith("mail") else "not_holdable"
            return goal_result("failed", goal, reason, 0, s, f"{rec['name']} cannot be given: {basis} (nothing pressed)")
        iid, name, pocket = rec["id"], rec["name"], rec.get("pocket")
        if mon.held_item == iid:
            return goal_result("failed", goal, "already_holding", 0, s, f"{mon.nickname} already holds {name}")
        bag = self._read_bag()
        rows = bag.get(pocket) if isinstance(bag, dict) else None
        if not isinstance(rows, list) or not any(r["id"] == iid for r in rows):
            return goal_result("failed", goal, "not_in_bag", 0, s, f"{name} is not in the {pocket} pocket (nothing pressed)")
        pidx = ((self.profile.layouts.get("Bag") or {}).get("pockets") or {}).get(pocket, {}).get("index")
        if pidx is None:
            return goal_result("failed", goal, "not_discovered", 0, s, f"the {pocket} pocket has no gBagPockets index")
        old =(self._item_table().get(mon.held_item) or {}).get("name") if mon.held_item else None

        def body(d, res):
            d.open_party()
            d.open_submenu(slot - 1)
            d.select_text("party_submenu", "ITEM", self._in_submenu(d, "SUMMARY"), "choose ITEM")
            d.select_text("party_submenu", "GIVE", lambda: d.screen() in ("bag", "field_bag"), "choose GIVE")
            d.bag_to_item(pidx, lambda: self._read_bag().get(pocket), iid, f"find {name}")
            d.tap("A", 40)                                  # the verified item: give it (or ask to swap)
            answered = False
            for i in range(FINISH_POLLS):
                if self._held(mon.personality) == iid:
                    break
                msg = d.message()
                if any(w in msg for w in SWAP_WORDS):
                    # the game's text names only the held item ("X is already holding one Potion. Would you like
                    # to switch the two items?"); the new one is the item whose bag slot we verified before A
                    if not (old and old.lower() in msg):
                        d.tap("B", 40)
                        raise MenuError("unexpected_prompt", f"a prompt that does not name the held item {old!r} is open: {msg!r}")
                    if not answered and d.yes_no():
                        if d.sel_cursor() != 0:
                            d.tap("B", 40)                  # B answers No: nothing swapped
                            raise MenuError("unexpected_prompt", f"the swap YES/NO cursor is not on YES ({msg!r}): pressed B (No)")
                        d.tap("A", 40)                      # YES, once: the prompt names the held item, cursor read
                        answered = True
                        d.wait(lambda: self._held(mon.personality) == iid, 6)     # let the swap play out
                        continue
                    if not answered:
                        d.tap("A", 40)          # "...one Potion." waits for a key (\\p) before the page with the YES/NO
                        d.wait(d.yes_no)
                        continue
                elif i >= 6 and d.screen() in ("bag", "field_bag"):
                    raise MenuError("unknown_screen", "the bag is still open after A (an item menu may be showing); nothing more pressed")
                d.c.advance(30)
            else:
                raise MenuError("menu_desync", f"{mon.nickname} does not hold {name} after the give"
                                + (f": it held {old}; take_item first, then give again" if old else ""))
            if not d.back_to_overworld():
                return res("failed", "not_closed", hint="given, but the menu did not close with B")
            if self._held(mon.personality) != iid:
                return res("failed", "not_given", hint="the held item changed back")
            return res("done", "given", self._state(), item_event={
                "type": "item_given", "item": name, "item_id": iid, "slot": slot, "personality": mon.personality,
                **({"replaced": old} if old else {})})

        return self._menu_run(goal, s, body, item=name)

    # -- use_item / use_repel ------------------------------------------------------------------
    @staticmethod
    def _at(party, i: int, personality):
        """party[i] while it is still the Pokémon with that personality, else None. Keyed by slot, not personality
        alone: a Ninjask and its Shedinja share one (CreateShedinja is a CopyMon, D-136); party order does not change
        during a use, a learn or an evolution (a new Shedinja is appended after the scene)."""
        m = party[i] if 0 <= i < len(party) else None
        return m if getattr(m, "personality", None) == personality else None

    def _bag_qty(self, rec: dict) -> int:
        rows = self._read_bag().get(rec.get("pocket"))
        return sum(r["qty"] for r in rows if r["id"] == rec["id"]) if isinstance(rows, list) else 0

    def _open_item_menu(self, d: MenuDriver, rec: dict, name: str, what: str, alias: bool = False) -> None:
        """Start menu -> BAG -> the item's pocket and position (verified) -> A -> its menu (2 x 2 with a blank cell for
        TMs and Key Items) -> the cursor onto USE (with ``alias``, the entry that runs USE's function: WALK on a bike
        being ridden), read back -> A."""
        rows = self._read_bag().get(rec.get("pocket"))
        pidx = ((self.profile.layouts.get("Bag") or {}).get("pockets") or {}).get(rec.get("pocket"), {}).get("index")
        if not isinstance(rows, list) or pidx is None:
            raise MenuError("not_discovered", f"the {rec.get('pocket')} pocket is not readable")
        d.open_start()
        d.select_text("start", "BAG", lambda: d.screen() in ("bag", "field_bag"), "open the bag")
        d.c.advance(90)
        d.bag_to_item(pidx, lambda: self._read_bag().get(rec.get("pocket")), rec["id"], f"find {name}")
        d.tap("A", 60)                                          # the verified item: opens its menu, selects nothing
        d.ctx_select(d.ctx_alias("USE") if alias else "USE", f"{name}'s menu ({what})")
        d.press_expect("A", lambda: d.screen() != "field_bag" or d.message() != "", what, retry=False)

    def _battle_text(self, d: MenuDriver) -> str | None:
        """gDisplayedStringBattle, flattened; None when the profile cannot read it."""
        try:
            return flat(read_screen(d.c, self.profile).text)
        except ProfileError:
            return None

    def _scenes(self, d: MenuDriver, allow_evolution: bool, notes: list, *, limit: int = 80, back=None):
        """Leave the menus with B, but watch for the scenes that can follow a use: a learn-move prompt (returned
        as a hand-over, nothing pressed) and an evolution (advanced only at its own text; B only when the tool was
        told not to allow it). Returns (reason, text) for a hand-over, or None. ``back(text)``: the party screen asks for
        the next use of a counted row, so it is left open: ("row_open", text), never after an evolution scene.

        The evolution scene writes "Congratulations! ... evolved into" to gStringVar4 but every later page (learned,
        trying to learn, delete a move?, stop learning?) to gDisplayedStringBattle (expansion evolution_scene.c), so
        the congratulations text stays in gStringVar4: A goes to it only while the battle buffer still holds what it
        held when the scene opened (nothing newer is on screen)."""
        texts = load_texts(getattr(self.profile, "rom_id", None))
        base, tried = None, False                               # the battle buffer before any scene page: stale
        for _ in range(limit):
            d.c.advance(30)
            sc = d.screen()
            msg = d.message()
            if sc != "overworld" and any(w in msg for w in LEARN_WORDS):   # in the overworld gStringVar4 is stale
                return "learn_move", msg
            if back is not None and sc == "party_menu" and back(msg):
                d.c.advance(30)
                if d.screen() == "party_menu" and d.message() == msg:
                    return "row_open", msg
            elif sc == "overworld":
                d.c.advance(30)
                if d.screen() == "overworld":
                    return None
            elif sc == "other":
                back = None
                bt = self._battle_text(d)
                if bt is None:
                    return "scene_unreadable", msg
                base = bt if base is None else base
                new = bt if bt != base else ""
                if any(w in new for w in SCENE_LEARN_WORDS) or texts.any(SCENE_LEARN_KEYS, new):
                    return "evolution_learn_move", new
                if "is evolving" in msg and not allow_evolution:
                    d.tap("B", 40)                              # the one B allowed at an evolution: told not to evolve
                    tried = True
                elif new and " learned " in f" {new} ":
                    d.tap("A", 40)                              # "X learned Y!": the newest page, re-read before each A
                elif new:
                    return "evolution_scene_text", new
                elif "stopped evolving" in msg:
                    d.tap("A", 40)                              # "Huh? X stopped evolving!" waits for a key
                    if "evolution cancelled (allow_evolution=False)" not in notes:   # the page may be read twice
                        notes.append("evolution cancelled (allow_evolution=False)")
                elif "evolved into" in msg or "congratulations" in msg:
                    if tried:                                   # a stone's scene ignores B (canStopEvo FALSE)
                        notes.append("evolution could not be stopped (allow_evolution=False): B does not stop this item's evolution")
                        tried = False
                    d.tap("A", 40)                              # past the result text only
            elif sc == "start_menu":
                d.close_start()
            else:
                d.tap("B", 60)
        raise MenuError("menu_desync", "the menus did not close with B")

    def _field_learn_packet(self, mon, move: str | None, text: str) -> dict:
        """The battle learn prompt's `packet` and `move` for a field learn prompt: `mon` as read at the
        question (a candy has raised its level), `move` the TM's, else read from the question; `packet_note` says why there is none."""
        from pipeline.battle.preview import move_learn_packet
        t = self.battle.tables
        if move is None and (m := re.search(r"(?:learn the move|make room for) (.+?)[.?!]", text, re.I)):
            move = m.group(1).strip()
        try:
            mid = t.move_id(move) if move else None
            if mid is None:
                return {"packet": None, "move": move, "packet_note": f"no packet: move {move!r} not resolved"}
            return {"packet": move_learn_packet(mon, mid, t), "move": t.move(mid).name}
        except Exception as e:  # noqa: BLE001 - the prompt is still handed over, nothing was pressed on it
            return {"packet": None, "move": move, "packet_note": f"packet failed: {type(e).__name__}: {e}"}

    def _scenes_handed(self, d: MenuDriver, allow_evolution: bool, notes: list, who, back=None):
        """_scenes, with an evolution's learn-move question handed to the battle actor (as after a battle) for the
        Pokémon whose personality ``who()`` names (read once the scene stopped there). Returns
        (hand, extra, steps): hand is (reason, text) or None; extra holds the hint, prompt and packet/move or actor for
        the result; steps are the actor's presses."""
        hand = self._scenes(d, allow_evolution, notes, back=back)
        if not hand or hand[0] == "row_open":
            return hand, {}, 0
        took = None
        if hand[0] == "evolution_learn_move":
            took = self.battle.adopt_field_evolution(who())
            if took.get("prompt_kind") == "learn_move" and took.get("packet"):
                hand = (hand[0], took["text"])
            else:
                hand = ("evolution_learn_refused", hand[1])
        kind, htext = hand
        extra = {"hint": f"{SCENE_HINTS[kind]} Text: {htext!r}" if kind in SCENE_HINTS else htext,
                 "prompt": {"kind": kind, "text": htext}}
        if took is not None:
            if kind == "evolution_learn_move":
                extra.update(packet=took["packet"], move=took.get("move"))
            else:
                extra["actor"] = {k: took.get(k) for k in ("status", "reason", "hint", "packet_note")}
        return hand, extra, (took or {}).get("steps", 0)

    @staticmethod
    def _close_error(e: Exception, what: str, read) -> dict:
        """The closing loop (_scenes_handed) raised ``e`` after the goal changed the game: ``read()`` what it changed
        so its events are kept, with reason not_closed (MenuError) or bridge_error and a hint. Nothing more is pressed
        (a B could cancel an evolution). Re-raises ``e`` when the state cannot be read: no event is invented."""
        try:
            got = read()
        except BRIDGE_ERRORS:
            raise e from None
        why = (f"the menus did not close: {e.hint}" if isinstance(e, MenuError)
               else f"the emulator bridge failed while closing the menus ({type(e).__name__}: {e})")
        return {**got, "reason": "not_closed" if isinstance(e, MenuError) else "bridge_error",
                "hint": f"{what}, but {why}. Nothing more was pressed: close the menus by hand, then check `team` and `bag`."}

    def row_texts(self) -> tuple[str, ...]:
        """What the party screen asks once an item is used and the game keeps that screen open for another: this ROM's
        fact mechanics.item_use_row ({screen: "party_menu", texts, evidence}). (): not known, so every use closes the menus."""
        fact = (getattr(self.profile, "mechanics", None) or {}).get("item_use_row") or {}
        return tuple(flat(t) for t in fact.get("texts") or ()) if fact.get("screen") == "party_menu" else ()

    def _row_open(self, rec: dict, slot: int, personality: int) -> bool:
        """The menu the last use left open is still the one to use ``rec`` on this Pokémon from: the party screen asks its
        question and the bag's cursor is on ``rec`` (the party cursor is read by party_cursor_to)."""
        d, rows = self.menus, self._read_bag().get(rec.get("pocket"))
        pidx = ((self.profile.layouts.get("Bag") or {}).get("pockets") or {}).get(rec.get("pocket"), {}).get("index")
        if self._row != (rec["id"], slot, personality) or pidx is None or not isinstance(rows, list):
            return False
        if d.screen() != "party_menu" or d.message() not in self.row_texts():
            return False
        pocket, pos, _ = d.bag_pos(pidx)
        return pocket == pidx and pos < len(rows) and rows[pos]["id"] == rec["id"]

    def _close_row(self) -> bool:
        """B from the menu a row left open to the overworld (True: there), never on a learn question."""
        d = self.menus      # screen(), not the state's mode: an open start menu reads as mode "dialogue"
        return d.screen() == "overworld" or (not any(w in d.message() for w in LEARN_WORDS) and d.back_to_overworld())

    def end_row(self, out: dict) -> dict:
        """``out``, a counted use's result, once the menu its last use may have left open is closed (no B in a battle)."""
        if self._row is None:
            return out
        d, self._row = self.menus, None
        n = d.presses
        try:
            shut = self._state().mode == "battle" or self._close_row()
            if "state_summary" in out:
                out = {**out, "state_summary": self._state().summary()}
        except BRIDGE_ERRORS:
            shut = False
        out = {**out, "steps": (out.get("steps") or 0) + d.presses - n}
        return out if shut else {**out, "status": "failed", "reason": "not_closed", "stopped": "not_closed", "hint": ". ".join(
            filter(None, ((out.get("hint") or "").rstrip(" ."), NOT_CLOSED)))}

    def _pick_for_script(self, goal: dict, s, rec: dict, slot) -> dict:
        """``rec`` picked in the bag a script opened to choose from (screen bag_choose), then the script's text read on. An
        error leaves that bag open: B would answer the script with no item."""
        d, name, pocket = self.menus, rec["name"], rec.get("pocket")
        if slot is not None:
            return goal_result("failed", goal, "bad_slot", 0, s, "a script asks for an item here, not a Pokémon: call without `slot`; nothing pressed")
        pidx = ((self.profile.layouts.get("Bag") or {}).get("pockets") or {}).get(pocket, {}).get("index")
        qty = self._bag_qty(rec)
        if pidx is None or qty < 1:
            return goal_result("failed", goal, "not_discovered" if pidx is None else "not_in_bag", 0, s,
                               f"{name} is not in a pocket of the bag this tool can read (nothing pressed; the bag is still open)")
        n = d.presses
        try:
            d.c.advance(90)                                 # the bag may still be fading in
            if d.bag_pos(pidx)[0] != pidx:                  # the game locks this bag to the pocket it opened
                return goal_result("failed", goal, "wrong_pocket", 0, s, f"{name} is in the {pocket} pocket, not the one the script opened (nothing pressed)")
            d.bag_to_item(pidx, lambda: self._read_bag().get(pocket), rec["id"], f"find {name}")
            d.press_expect("A", lambda: self._state().screen != "bag_choose", f"choose {name}", retry=False)
        except MenuError as e:
            return goal_result("interrupted", goal, e.reason, d.presses - n, self._state(), e.hint)
        out = self._advance_loop(goal, d.presses - n, [], MAX_PRESSES)
        return {**out, "picked": name, "bag_changes": {name: {"before": qty, "after": self._bag_qty(rec)}}}

    def use_item(self, item: str, slot: int | None = None, move: int | None = None, *,
                 allow_evolution: bool = True, allow_over_cap: bool = False, stay: bool = False) -> dict:
        """``stay``: another use of this item on this Pokémon follows (a counted use). Where row_texts knows the screen, the
        menu is left open for it (`menu_open` in the result), and the caller ends the row with end_row."""
        goal = {"type": "use_item", "item": item, "slot": slot, "move": move}
        s = self._state()
        rec, near = self._find_item(item)
        if rec is None:
            return goal_result("failed", goal, "unknown_item", 0, s, f"no item {item!r}" + (f"; did you mean {near}" if near else ""))
        name, iid = rec["name"], rec["id"]
        if s.screen == "bag_choose":
            return self._pick_for_script(goal, s, rec, slot)
        if "repel" in name.lower():
            return goal_result("failed", goal, "use_repel", 0, s, "repels have their own tool: use_repel")
        if name.lower() in {v.lower() for v in RODS.values()}:
            return goal_result("failed", goal, "use_fish", 0, s, f"{name} has its own tool: fish (nothing pressed)")
        tm = rec.get("pocket") == "TM/HM"
        if not tm and (not rec.get("field_use") or self._cannot_use(rec)):
            return goal_result("failed", goal, "not_usable", 0, s, f"{name} has no field use (nothing pressed)")
        if name == MACH_BIKE:
            bs = self._bike_state()
            return self._use_bike(not bs["mach"] if bs else True)
        if not tm and rec["field_use"] not in PARTY_USES:
            return self._use_no_target(goal, s, rec, slot)
        mon = self._slot(s, slot) if slot is not None else None
        if mon is None:
            return goal_result("failed", goal, "needs_slot" if slot is None else "bad_slot", 0, s,
                               f"{name} is used on a party Pokémon: slot 0..{len(s.party) - 1} (counted from 0) or its nickname")
        if mon.hp <= 0:
            return goal_result("failed", goal, "dead", 0, s, f"{mon.nickname} has 0 HP (dead): no item is used on it")
        pp_up = name.lower() in ("pp up", "pp max")      # the item data gives them a plain party use, yet the game asks for a move
        needs_move = rec.get("field_use") == 5 or pp_up
        if needs_move and not (isinstance(move, int) and 0 <= move <= 3):
            return goal_result("failed", goal, "needs_move", 0, s, f"{name} {'raises' if pp_up else 'restores'} one move's PP: pass move 0-3")
        n_moves = sum(1 for m in mon.moves if m)
        if needs_move and not mon.moves[move]:
            return goal_result("failed", goal, "no_such_move", 0, s,
                               f"{mon.nickname} has no move in slot {move} (moves 0-{n_moves - 1}); nothing pressed")
        if pp_up and mon.pp_bonuses[move] >= PP_UPS_MAX:
            return goal_result("failed", goal, "pp_up_limit", 0, s,
                               f"{mon.nickname}'s move {move} has had {PP_UPS_MAX} PP Ups, the most a move takes: its PP goes "
                               "no higher (nothing pressed)")
        if self._bag_qty(rec) < 1:
            return goal_result("failed", goal, "not_in_bag", 0, s, f"{name} is not in the bag (nothing pressed)")
        before, qty0 = mon, self._bag_qty(rec)
        notes: list = []
        handoff: list = []

        # a menu the last use left open: gone on from, or (not the screen it left) closed and opened again
        row = self._row is not None and s.mode != "battle" and self.menus.screen() != "overworld"
        in_menu, n = row and self._row_open(rec, slot, mon.personality), self.menus.presses
        try:
            if row and not in_menu and not self._close_row():
                self._row = None
                return goal_result("failed", goal, "not_closed", self.menus.presses - n, s, NOT_CLOSED)
        except BRIDGE_ERRORS as e:                              # _row stays: end_row closes it or says it could not
            return goal_result("interrupted", goal, "bridge_error", self.menus.presses - n, s,
                               f"the emulator bridge failed while closing the menu ({type(e).__name__}: {e})")
        n = self.menus.presses - n
        texts = self.row_texts() if stay and not tm and not needs_move else ()
        # kept until this use returns: end_row closes the menu when an error leaves it
        self._row = (iid, slot, mon.personality) if row or texts else None

        def body(d, res):
            if not in_menu:
                self._open_item_menu(d, rec, name, f"use {name}")
                if tm:
                    self._tm_prompts(d, rec)
                if not d.wait(lambda: d.screen() == "party_menu", 10):
                    raise MenuError("menu_desync", f"USE did not open the party screen for {name}")
                d.c.advance(90)
            d.party_cursor_to(slot - 1)
            asked = [d.message()] if texts else []
            self._cast_reset()                                  # the refusal is printed straight from ROM (gTextPrinters)
            d.tap("A", 60)
            if needs_move:
                # the game's move list: an sMenu with one entry per known move in an 8-tile-high window (party_menu.c)
                def move_list():
                    sn = d._snap()
                    return bool(sn.window_open and sn.window_height == 8 and sn.menu["min"] == 0
                                and sn.menu["max"] == n_moves - 1)
                if not d.wait(move_list, 12):
                    raise MenuError("menu_desync", f"{name}: the move list did not open (nothing chosen)")
                d.move_cursor(d._addr("sMenu") + 2, move, f"{name} -> move {move}")
                if not move_list() or d.sel_cursor() != move:
                    raise MenuError("menu_desync", f"{name}: move cursor not on move {move}")
                d.tap("A", 60)
            # "It won't have any effect." never reaches gStringVar4 (party_menu.c prints gText_WontHaveEffect directly and
            # gStringVar4 keeps "Use on which POKéMON?"): keep the first new printer text seen while waiting
            first: list = []

            def settled() -> bool:
                if not first and (t := self._cast_text(d)):
                    first.append(t)
                return (self._changed(before, self._at(self._state().party, slot - 1, mon.personality))
                        or self._bag_qty(rec) < qty0 or (not allow_evolution and "is evolving" in d.message()))
            done = d.wait(settled, 14)
            text = first[0] if first else d.message()

            def back(msg: str) -> bool:
                # the question of the use before stays in gStringVar4 until this use's own text: it must have changed once
                if asked and msg != asked[0]:
                    asked.clear()
                return not asked and msg in texts

            def used() -> dict:
                st = self._state()
                now = self._at(st.party, slot - 1, mon.personality) or mon
                q1 = self._bag_qty(rec)
                ev = self._use_events(before, now, slot, tm, name)
                return {"st": st, "changed": self._changed(before, now) or q1 < qty0, "new_events": ev["new"],
                        "item_event": ev["item"], "qty": {"before": qty0, "after": q1}}

            try:
                hand, extra, steps = self._scenes_handed(d, allow_evolution, notes, lambda: mon.personality,
                                                         back if texts and done else None)
            except (MenuError, *BRIDGE_ERRORS) as e:
                got = self._close_error(e, f"used {name}", used)
                if not got.pop("changed"):
                    raise                                       # nothing was used: _menu_run's handling
                return res("failed", got.pop("reason"), got.pop("st"), got.pop("hint"), notes=notes, **got)
            left_open = hand is not None and hand[0] == "row_open"
            if left_open:
                hand = None
            got = used()
            if hand:
                handoff.append(hand)
                if hand[0] == "learn_move":
                    extra = {**extra, **self._field_learn_packet(self._at(got["st"].party, slot - 1, mon.personality) or mon,
                                                                 rec.get("tm_move_name") if tm else None, hand[1])}
                    self._learn_allow_evo = allow_evolution   # learn_move answers it and plays what follows
                    # the game spends the TM only after the learn: field_learn_move reads the count again
                    self._tm_pending = ({"item": name, "item_id": iid, "qty_before": qty0,
                                         "move": rec.get("tm_move_name")} if tm else None)
                    if tm:                  # one item_used per TM: field_learn_move writes it once the move is learned
                        got.pop("item_event")
            if not got.pop("changed") and not hand:
                # party_menu.c ItemUseCB_TMHM: gText_PkmnCantLearnMove / gText_PkmnAlreadyKnows, then the menu closes
                why = tm and ("cannot_learn" if "not compatible" in text else "already_knows" if "already knows" in text else None)
                if why:
                    return res("failed", why, got["st"], f"the game's response: {text!r} (the TM was not used up)")
                cap =(" The game has its own level cap on Rare Candy (expansion B_RARE_CANDY_CAP): at or over it the game "
                       "refuses, and allow_over_cap only lifts the pipeline's own refusal, it cannot override the game."
                       if name == "Rare Candy" else "")
                return res("failed", "no_effect", got["st"], f"the game's response: {text!r} (the item was not used up).{cap}")
            out = res("interrupted" if hand else "done", hand[0] if hand else "used", got.pop("st"), notes=notes,
                      **got, **extra)
            out["steps"] += steps
            if left_open:
                out["menu_open"] = True
            return out

        out = self._menu_run(goal, s, body, item=name, in_menu=in_menu)
        out["steps"] += n
        if not out.get("menu_open"):
            self._row = None
        return out

    def _cannot_use(self, rec: dict) -> bool:
        """The item has no field function (a ball), or the game's "can't use that here" one: the function most bag-menu
        items share (item_use.c ItemUseOutOfBattle_CannotUse)."""
        fn = rec.get("field_use_func", "")
        if fn is None:
            return True
        funcs = Counter(r.get("field_use_func") for r in self._item_table().values() if r.get("field_use") == BAG_MENU_USE)
        return bool(fn and funcs) and fn == funcs.most_common(1)[0][0]

    def _bag_counts(self) -> dict[str, int]:
        out = Counter()
        for rows in self._read_bag().values():
            for r in rows if isinstance(rows, list) else ():
                out[r["name"]] += r["qty"]
        return out

    def _use_no_target(self, goal: dict, s, rec: dict, slot: int | None) -> dict:
        """USE on an item the ROM's item data gives no party target: what it did is the bag before and after and the
        game's text. Only B follows USE, so nothing it asks is answered yes."""
        name = rec["name"]
        if self._bag_qty(rec) < 1:
            return goal_result("failed", goal, "not_in_bag", 0, s, f"{name} is not in the bag (nothing pressed)")
        bag0 = self._bag_counts()
        notes = [f"{name} is not used on a party Pokémon: slot ignored"] if slot is not None else []

        def body(d, res):
            self._open_item_menu(d, rec, name, f"use {name}")
            d.wait(lambda: self._bag_counts() != bag0, 12)
            text = d.message()
            closed = d.back_to_overworld()
            bag1 = self._bag_counts()
            diff = {n: {"before": bag0[n], "after": bag1[n]} for n in sorted({*bag0, *bag1}) if bag0[n] != bag1[n]}
            hint = f"the game's response: {text!r}" + ("" if diff else "; the bag did not change, so read the response "
                                                       "for whether it worked")
            event = {"item_event": {"type": "item_used", "item": name, "item_id": rec["id"], "bag_changes": diff}} if diff else {}
            if not closed and self._state().mode == "battle":     # Honey: the MCP layer adds the battle_turn hint
                return res("interrupted", "battle", self._state(), notes=notes, bag_changes=diff, **event)
            if not closed:
                return res("failed", "not_closed", self._state(), f"{hint}. The screen after USE did not close with B: "
                           "close it by hand", notes=notes, bag_changes=diff, **event)
            return res("done", "used" if diff else "used_unverified", self._state(), hint, notes=notes, bag_changes=diff, **event)

        return self._menu_run(goal, s, body, item=name)

    def _use_bike(self, on: bool) -> dict:
        """Get on (`on`) or off the Mach Bike: SELECT when the save reads it registered (profile `sb1.registeredItem`),
        else the bag's USE, WALK while riding (a key item with no party target: item_use.c ItemUseOutOfBattle_Bike
        closes the bag and GetOnOffBike flips the avatar's flag). Done when the Mach bit (FieldMixin._bike_state) reads `on`."""
        goal = {"type": "use_bike", "on": on}
        s = self._state()
        bs = self._bike_state()
        if bs is None:
            return goal_result("failed", goal, "bike_state_unverified", 0, s, BIKE_UNVERIFIED)
        if bs["mach"] == on:
            return {**goal_result("done", goal, "already", 0, s), "bike": bs}
        rec = self._find_item(MACH_BIKE)[0]
        if rec is None or self._bag_qty(rec) < 1:
            return goal_result("failed", goal, "no_mach_bike", 0, s, "no Mach Bike in the bag (nothing pressed)")
        reason = "got_on" if on else "got_off"
        if s.mode == "overworld" and self._registered_item() == rec["id"]:
            self.client.press([KeyPress(keys=("Select",), hold=2, release=30)])
            self.client.advance(60)
            st = self._state()
            if (self._bike_state() or {}).get("mach") == on:
                return {**goal_result("done", goal, reason, 1, st), "bike": self._bike_state()}
            return goal_result("failed", goal, "bike_refused", 1, st, f"SELECT (the bike is registered) did not "
                               f"{'get on' if on else 'get off'}: on screen {st.text!r}")

        def body(d, res):
            self._open_item_menu(d, rec, rec["name"], f"use {rec['name']}", alias=True)
            ok = d.wait(lambda: (self._bike_state() or {}).get("mach") == on, 12)
            text = d.message()
            closed = d.back_to_overworld()
            if not ok:
                return res("failed", "bike_refused", self._state(), f"the game's response: {text!r}"
                           + ("" if closed else " (the bag did not close with B: close it by hand)"))
            return res("done", reason, self._state(), bike=self._bike_state())

        return self._menu_run(goal, s, body, item=rec["name"])

    def _registered_item(self) -> int | None:
        """The item on SELECT (save block 1 registeredItem, profile `sb1.registeredItem`); None when not in the profile."""
        syms = self.profile.symbols
        if "sb1.registeredItem" not in syms or "gSaveBlock1Ptr" not in syms:
            return None
        base = int.from_bytes(self.client.read(syms["gSaveBlock1Ptr"].addr, 4), "little")
        return int.from_bytes(self.client.read(base + syms["sb1.registeredItem"].addr, 2), "little")

    def _tm_prompts(self, d: MenuDriver, rec: dict) -> None:
        """USE on a TM plays "Booted up a TM." / "It contained <move>." and asks "Teach <move> to a POKéMON?": A through the
        plain texts, A on YES only for that question naming ``rec``'s move (cursor verified on YES), then the party screen."""
        move = " ".join(str(rec.get("tm_move_name") or "").lower().split())
        for _ in range(12):
            if d.screen() == "party_menu":
                return
            msg = d.message()
            if d.yes_no():
                if "teach" not in msg or not move or move not in msg:
                    d.tap("B", 60)              # another TM's move (or an unknown one) under the cursor: never YES
                    raise MenuError("menu_desync", f"the TM question {msg!r} does not name {rec['name']}'s move {move!r}: pressed B")
                if d.sel_cursor() != 0:
                    d.tap("B", 60)
                    raise MenuError("unexpected_prompt", f"a YES/NO that is not the TM question is open ({msg!r}): pressed B")
                d.tap("A", 70)
            elif "booted up" in msg or "it contained" in msg:
                d.tap("A", 70)
            else:
                d.c.advance(30)

    def _page_waits(self) -> bool:
        """A text printer stopped at a page break of gStringVar4: the last character it took is \\p or \\l, and it takes
        no other before a press (text.c RenderText). False when the printers cannot be read."""
        var = self.profile.symbols.get("gStringVar4")
        return var is not None and any(var.addr < p < var.addr + var.size and self.client.read(p - 1, 1)[0] in PAGE_BREAKS
                                       for p in self._printer_ptrs() or ())

    def field_learn_move(self, forget: int | None) -> dict:
        """The field's learn-a-move question (a TM, Rare Candy, tutor or relearner on a Pokémon that knows four moves): "Should
        a move be deleted and replaced with X?" or "...make room for X?" is open, or "Which move should be forgotten?". ``forget`` 0-3 answers YES, goes through "Which move should be
        forgotten?" to the forget screen, puts the cursor (the summary screen's byte, calibrated with Down, Down, Up, Up and read back
        after every press) on that move and presses A; ``None`` answers No and then YES to "Stop trying to teach X?", where the game asks it. Presses nothing when
        that question is not open."""
        goal = {"type": "learn_move", "forget": forget, "field": True}
        s = self._state()
        d = self.menus
        sig = self.profile.mode_signatures.get("move_forget")
        miss = [m for m in learn_discovered(self.profile, slot=forget is not None) if m != "battle_signatures.yes_no"]
        if miss:
            return goal_result("failed", goal, "not_discovered", 0, s, f"needs {', '.join(miss)}: run `nuz discover <rom> "
                               "--only learn_move` at this prompt (test run); nothing pressed")
        if forget is not None and not (isinstance(forget, int) and 0 <= forget <= 3):
            return goal_result("failed", goal, "bad_slot", 0, s, "forget is a move slot 0-3, or None to skip")
        p0 = d.presses

        def res(status, reason, hint=None, **kw):
            out = goal_result(status, goal, reason, d.presses - p0, self._state(), hint)
            out.update(kw)
            return out

        species0 = [(getattr(m, "personality", None), getattr(m, "species", None)) for m in s.party]
        tm = self._tm_pending

        def evolutions() -> list:
            party = self._state().party
            return [{"type": "evolution", "from": self._species_name(sp), "to": self._species_name(m.species),
                     "to_species": m.species, "slot": i + 1, "personality": p}
                    for i, (p, sp) in enumerate(species0)
                    if (m := self._at(party, i, p)) is not None and getattr(m, "species", None) != sp]

        def finish(reason: str, what: str, learned) -> dict:
            """Close the menus, then read ``learned()`` (the move diff): the game writes the move only after the
            "1, 2, and... Poof!" pages on the party menu are pressed (party_menu.c Task_PartyMenuReplaceMove), and
            closing the menus is what presses them. A Rare Candy's learn can go on into its evolution (party_menu.c
            Task_TryLearningNextMove -> PartyMenuTryEvolution): it follows the allow_evolution of the use_item that
            raised the question (kept for a further level-up question) and hands its learn-move question to the
            battle actor."""
            who = lambda: next((e["personality"] for e in evolutions()), -1)   # noqa: E731
            allow, notes = self._learn_allow_evo, []
            def read() -> dict:
                got = learned()
                got["new_events"] += evolutions()
                return got

            try:
                hand, extra, steps = self._scenes_handed(d, allow, notes, who)
            except (MenuError, *BRIDGE_ERRORS) as e:
                self._learn_allow_evo, self._tm_pending = True, None
                got = self._close_error(e, what, read)
                return res("failed", got.pop("reason"), got.pop("hint"), notes=notes, **got)
            got = learned()
            if not hand and reason == "replaced" and not got["learned"]:
                status, reason, what = "failed", "not_verified", ("pressed the forget A and the result pages and closed "
                                                                  "the menus, but no party Pokémon's moves changed: check `team`")
            elif not hand and reason == "not_verified":
                status = "failed"
            else:
                status, reason = ("interrupted", hand[0]) if hand else ("done", reason)
            self._learn_allow_evo = allow if hand and hand[0] == "learn_move" else True
            self._tm_pending = None
            if tm:
                got["qty"] = {"before": tm["qty_before"], "after": self._bag_qty(self._item_table()[tm["item_id"]])}
            out = res(status, reason, new_events=got.pop("new_events") + evolutions(), notes=notes,
                      **{"hint": what, **got, **extra})
            out["steps"] += steps
            return out

        try:
            on_forget = d._snap().cb2 == sig
            q, yn, sc = d.message(), not on_forget and d.yes_no(), d.screen()
            asks = any(w in q for w in ASK_WORDS)
            # its "\p" waits for an A before the forget screen opens: the player may stop there (odyssey-01-6 e023411)
            which = not on_forget and not yn and sc in ("party_menu", "other") and "which move should be forgotten" in q
            # a TM counts only for the question naming its move (or the forget screen that question opened): a TM the
            # player finished by hand must not turn a later move tutor's learn into a tm_taught
            if tm and not (tm.get("seen") if on_forget or which else
                           tm.get("move") and f"replaced with {flat(tm['move'])}?" in flat(q or "")):
                tm = self._tm_pending = None
            elif tm:
                tm["seen"] = True
            # the party menu's question is ONE gStringVar4 with two page breaks (expansion strings.c
            # gText_PkmnNeedsToReplaceMove): use_item hands over on page 1, the YES/NO opens after two more pages
            # the move relearner's (its own screen, "other") pages the same way
            paging = not on_forget and not which and not yn and sc in ("party_menu", "other") and asks
            if not on_forget and not which and not paging and not (yn and asks):
                self._tm_pending = None             # its question is not open: the TM's learn is over
                return res("failed", "not_my_turn", "the field's 'Should a move be deleted...?' question is not open; nothing pressed")
            if forget is None and not on_forget and sc != "party_menu":
                self._tm_pending = None
                return res("failed", "not_supported", "this screen's No (a move relearner's) is not handled: answer it by "
                           "hand with press_buttons B, `look` after each; nothing pressed")
            hm = self._hm_forget_check(d, forget)
            if hm:
                return res("failed", "forget_refused", hm)
            if paging:
                for _ in range(2):
                    # until the page has printed and waits for its A; the whole of PAGE_FRAMES (sized for slow text)
                    # where the printers are not in the profile (an A while it prints only speeds it up)
                    d.wait(lambda: d.yes_no() or self._page_waits(), PAGE_FRAMES // POLL_FRAMES + 1)
                    if d.yes_no() or d.message() != q or d.screen() != sc:
                        break
                    at = self._printer_ptrs() if self._page_waits() else None
                    d.tap("A", 30)                                      # a page turn of that same question
                    # a page that turns late would take a second A too, and that one would answer the YES/NO
                    if at is not None and not d.wait(lambda: self._printer_ptrs() != at, PAGE_FRAMES // POLL_FRAMES + 1):
                        break
                if not d.wait(d.yes_no, 12) or d.message() != q:
                    self._tm_pending = None
                    return res("interrupted", "menu_desync", "turned the question's pages with A but its YES/NO did not "
                               f"open (screen shows {d.message()!r}); nothing more pressed")
            if forget is None:
                who = self._learner(d)
                # No, or B on the forget screen (twice at most: the first may only close "HM moves can't be
                # forgotten"): both lead to "Stop trying to teach X?", or straight
                # to "<mon> did not learn the move X." where the game asks no confirmation (P_ASK_MOVE_CONFIRMATION)
                for _ in range(2 if on_forget else 1):
                    d.tap("B", 80)
                    if d.wait(lambda: d._snap().cb2 != sig, 6):
                        break
                declined = lambda: "did not learn" in d.message()   # noqa: E731
                if not d.wait(lambda: declined() or d.yes_no(), 12) or not declined() and (
                        d.sel_cursor() != 0 or "stop trying to teach" not in d.message()):
                    raise MenuError("menu_desync", "'Stop trying to teach' is not open with the cursor on YES")
                asked = re.search(r"^stop trying to teach (.+)\?$|did not learn the move (.+?)\.", d.message())
                skip = {"type": "move_skipped", "move": tm["move"] if tm else asked and self._move_named(asked[asked.lastindex]),
                        "slot": who and who[0] + 1, "personality": who and getattr(who[1], "personality", None),
                        **({"item": tm["item"]} if tm else {})}
                if unknown := [k for k in ("move", "slot", "personality") if skip[k] is None]:
                    skip["unknown"] = unknown
                if not declined():
                    d.tap("A", 90)
                # as the battle learn: the skip is logged only once the game says "<mon> did not learn <move>."
                if not d.wait(declined, 12):
                    return finish("not_verified", "pressed A on 'Stop trying to teach?' but 'did not learn' never showed: "
                                  "the skip is not confirmed and not logged; check `team`",
                                  lambda: {"learned": False, "new_events": []})
                name = (getattr(who[1], "nickname", None) if who else None) or "the Pokémon"
                return finish("skipped", f"{name} did not learn {skip['move'] or 'the move'}",
                              lambda: {"learned": False, "new_events": [skip]})
            if not on_forget:
                if not which:
                    if d.sel_cursor() != 0:
                        raise MenuError("menu_desync", "the YES/NO cursor is not on YES")
                    d.tap("A", 90)                                      # YES -> "Which move should be forgotten?"
                d.tap("A", 90)
                if not d.wait(lambda: d._snap().cb2 == sig, 12):
                    raise MenuError("menu_desync", "the forget-move screen did not open")
                d.c.advance(60)
            before_all = [(getattr(m, "personality", None), list(getattr(m, "moves", None) or [])) for m in self._state().party]

            def learned() -> dict:
                """The party diff against before_all: the moves and the move_learned events (none while RAM is unchanged)."""
                learner, before, after = None, [], []
                party = self._state().party
                for i, (p, old) in enumerate(before_all):
                    m = self._at(party, i, p)
                    if m is not None and any(x and x not in old for x in getattr(m, "moves", ())):
                        learner, before, after = (i, m), old, m.moves
                        break
                new = [m for m in after if m and m not in before]
                # slot: the party slot counted from 1 (as since the first run); move_slot: the new move's index
                events = [{"type": "tm_taught" if tm else "move_learned", "move": m, "slot": learner[0] + 1,
                           "personality": learner[1].personality, "move_slot": list(after).index(m),
                           "forgot": next((b for b in before if b not in after), None),
                           **({"item": tm["item"]} if tm else {})} for m in new]
                out = {"moves": {"before": before, "after": list(after)}, "learned": bool(new), "new_events": events}
                if tm and new:
                    out["item_event"] = self._use_events(s.party[learner[0]], learner[1], learner[0] + 1, True,
                                                         tm["item"])["item"]
                return out

            # the cursor byte is calibrated on the screen (Down, Down, Up, Up): no address of the summary struct is fixed
            addrs, why = calibrate_cursor(d.c, lambda k: d.tap(k, 30), 0)
            if addrs is None:          # no B: on this screen B starts "Stop trying to teach?"
                self._tm_pending = None
                return res("failed", "menu_desync", f"the forget screen's cursor could not be found ({why}); pressed "
                           "Down, Down, Up, Up there (then maybe Up, Up, Down, Down), no A on a move. By hand: press_buttons "
                           "Up/Down one row at a time (`look` after each) to the move, A, then advance_dialog")
            d.move_cursor(addrs, forget, "forget screen cursor")   # drops candidates that stop tracking
            if len(addrs) > 1 and any(d.c.read(a, 1)[0] != forget for a in addrs):   # all candidates agree before A
                self._tm_pending = None
                return res("failed", "menu_desync", "the forget cursor's candidate bytes disagree; no A on a move. By "
                           "hand: press_buttons Up/Down one row at a time (`look` after each) to the move, A, then "
                           "advance_dialog")
            if d.c.read(addrs[0], 1)[0] != forget:
                raise MenuError("menu_desync", "the forget cursor is not on the chosen move")
            d.tap("A", 90)
            for _ in range(30):
                if d.screen() in ("party_menu", "overworld", "field_bag", "bag", "dialogue"):   # dialogue: a relearner's script
                    break
                msg = d.message()
                if "forgotten" in msg and d._snap().cb2 == sig:      # still on the forget screen: refused, or slow
                    if d.wait(lambda: d._snap().cb2 != sig, 4):
                        continue                                       # it was only slow to close
                    allowed = (getattr(self.profile, "mechanics", None) or {}).get("can_forget_hm") is True
                    why = "was not forgotten" if allowed else "is an HM move and can't be forgotten"
                    return res("failed", "forget_refused",
                               f"move slot {forget} {why}; the forget screen is still open. "
                               "Call learn_move again with another slot, or learn_move(None) to keep the old moves "
                               "(it backs out with B and closes the menus). Do not press A by hand.", **learned())
                if "forgotten" in msg and d.wait(lambda: "forgotten" not in d.message(), 12):
                    continue                    # a relearner's fade back from the forget screen still shows it
                if "is evolving" in msg:                               # the learn started an evolution: finish() plays it
                    break
                # the stale "Which move should be forgotten?" (e.g. an HM refused) contains "forgot" but must not earn an A
                if "forgotten" in msg or not any(w in msg for w in LEARN_TEXTS):
                    self._tm_pending = None     # the menus are left as they are: the TM's learn is over
                    return res("interrupted", "unexpected_text", f"after the forget press the screen shows {msg!r}, not the learn texts; nothing more pressed",
                               **learned())
                d.tap("A", 60)
            return finish("replaced", "the move was replaced", learned)
        except MenuError as e:
            self._tm_pending = None                 # the menus are closed (or left as they are): the TM's learn is over
            back = d.back_to_overworld() if d.presses > p0 else True
            return res("interrupted", e.reason, e.hint + ("" if back else " (could not close the menus with B)"))

    def scene_learn_move(self, forget: int | None, reason: str) -> dict:
        """learn_move answered by the battle actor (a battle, or an evolution scene it stopped at or adopted). When
        an adopted field scene hands back to the party menu or bag, those menus are closed here and the result is
        done/replaced or done/skipped with the actor's move_learned / move_skipped events (the evolution and the
        item use were reported by use_item's hand-over)."""
        r = self.battle.learn_move(forget, reason)
        if r.get("reason") != "field_scene_closed":
            return r
        d = self.menus
        p0, why = d.presses, "the menus did not close with B"
        try:
            closed = d.back_to_overworld()
        except BRIDGE_ERRORS as e:          # keep the learn's events: they are logged from this result
            closed, why = False, f"{type(e).__name__}: {e}"
        out = goal_result("done" if closed else "failed", r["goal"], ("skipped" if forget is None else "replaced")
                          if closed else "not_closed", r["steps"] + d.presses - p0, self._state(),
                          None if closed else f"the learn is done, but {why}: close them by hand")
        out["new_events"] = r["new_events"]
        return out

    def _hm_forget_check(self, d: MenuDriver, forget: int | None) -> str | None:
        """Why move slot ``forget`` can't be forgotten (an HM move: the game refuses it), or None. The learner is the
        party slot the item was used on (gPartyMenu.slotId, the party cursor byte); unreadable -> None (not checked)."""
        if (getattr(self.profile, "mechanics", None) or {}).get("can_forget_hm") is True:
            return None
        who = self._learner(d) if forget is not None else None
        if who is None:
            return None
        idx, mon = who
        moves = getattr(mon, "moves", None) or []
        if forget >= len(moves):
            return None
        from pipeline.battle.preview import hm_moves

        if moves[forget] not in hm_moves(self._item_table()):
            return None
        return (f"move slot {forget} of {getattr(mon, 'nickname', None) or f'party slot {idx}'} is an HM move and "
                "can't be forgotten; nothing pressed. Call learn_move again with another slot, or learn_move(None) to "
                "keep the old moves.")

    def _learner(self, d: MenuDriver) -> tuple[int, object] | None:
        """(party index, Pokémon) the item was used on (gPartyMenu.slotId, the party cursor byte); None when unreadable."""
        sym = self.profile.symbols.get("gPartyMenuCursor")
        if sym is None:
            return None
        party = self._state().party
        idx = d.c.read(sym.addr, 1)[0]
        return (idx, party[idx]) if idx < len(party) else None

    def _species_name(self, sid):
        """A species' name for the log (D-189); its id when the tables cannot be read."""
        try:
            return self.battle.tables.species(sid).name
        except Exception:  # noqa: BLE001
            return sid

    def _move_named(self, text: str) -> str | None:
        """The move's own name for the game's (lowercased) text of it; None when the tables do not know it."""
        try:
            t = self.battle.tables
            i = t.move_id(text)
            return t.move(i).name if i is not None else None
        except Exception:  # noqa: BLE001
            return None

    def _changed(self, before, now) -> bool:
        if now is None:
            return False
        return any(getattr(before, k, None) != getattr(now, k, None)
                   for k in ("hp", "status", "level", "species", "moves", "pp"))

    def _use_events(self, before, now, slot: int, tm: bool, name: str) -> dict:
        p = before.personality
        new: list[dict] = []
        if now.species != before.species:
            new.append({"type": "evolution", "from": self._species_name(before.species), "to": self._species_name(now.species),
                        "to_species": now.species, "slot": slot, "personality": p})
        if now.level > before.level:
            new.append({"type": "level_up", "level": now.level, "slot": slot, "personality": p, "species": now.species})
        learned = [m for m in now.moves if m and m not in before.moves]
        for m in learned:
            new.append({"type": "tm_taught" if tm else "move_learned", "move": m, "slot": slot, "personality": p, "item": name,
                        "move_slot": list(now.moves).index(m)})
        # field item/level/move events log `slot` counted from 1, as since the first run; the MCP shows them from 0
        item = {"type": "item_used", "item": name, "slot": slot, "personality": p,
                "effect": {"hp": [before.hp, now.hp], "level": [before.level, now.level],
                           "status": [before.status, now.status], "pp": [list(before.pp), list(now.pp)]}}
        return {"new": new, "item": item}

    def use_repel(self, item: str | None = None) -> dict:
        goal = {"type": "use_repel", "item": item}
        s = self._state()
        bag = self._read_bag()
        cands = [r for rows in bag.values() if isinstance(rows, list) for r in rows if "repel" in r["name"].lower()]
        if item:
            rec, near = self._find_item(item)
            if rec is None or "repel" not in rec["name"].lower():
                return goal_result("failed", goal, "not_a_repel", 0, s, f"{item!r} is not a repel" + (f"; did you mean {near}" if near else ""))
            cands = [r for r in cands if r["id"] == rec["id"]]
        if not cands:
            return goal_result("failed", goal, "not_in_bag", 0, s, "no repel in the bag (nothing pressed)")
        rec = dict(self._item_table()[cands[0]["id"]])
        name = rec["name"]
        qty0, notes = self._bag_qty(rec), []

        def body(d, res):
            self._open_item_menu(d, rec, name, f"use {name}")
            ok = d.wait(lambda: self._bag_qty(rec) < qty0, 12)
            text = d.message()
            hand = self._scenes(d, True, notes)
            q1 = self._bag_qty(rec)
            if not ok and q1 >= qty0:
                return res("failed", "no_effect", self._state(), f"the game's response: {text!r} (the repel was not used up)")
            return res("done", "used", self._state(), qty={"before": qty0, "after": q1}, notes=notes,
                       item_event={"type": "repel_used", "item": name, "item_id": rec["id"], "qty_before": qty0, "qty_after": q1})

        return self._menu_run(goal, s, body, item=name)

    # -- Exp. Share ------------------------------------------------------------------------------
    def _exp_share_rec(self) -> dict | None:
        iid = ((self.profile.mechanics or {}).get("exp_share") or {}).get("item")
        return self._item_table().get(iid) if iid is not None else self._find_item("Exp. Share")[0]

    def exp_share(self) -> dict:
        """{have, on, kind, source}, read-only. kind from profile mechanics.exp_share (`nuz extract --only items`):
        party (a key item toggling I_EXP_SHARE_FLAG: on is that flag), held (on: a party Pokemon holds it), none,
        unknown (not extracted). on is None when it cannot be read."""
        m = (self.profile.mechanics or {}).get("exp_share")
        kind = (m or {}).get("kind", "unknown")
        if kind == "none":
            return {"have": False, "on": None, "kind": "none", "source": "this ROM has no Exp. Share item"}
        rec = self._exp_share_rec()
        have = bool(rec) and self._bag_qty(rec) > 0
        if kind == "held":
            held = bool(rec) and any(getattr(p, "held_item", None) == rec["id"] for p in self._state().party)
            return {"have": have or held, "on": held, "kind": "held",
                    "source": "a held item: on means a party Pokemon holds it (give_item / take_item)"}
        if kind != "party":
            return {"have": have, "on": None, "kind": "unknown",
                    "source": "profile has no mechanics.exp_share: run `nuz extract <rom> --only items`"}
        flag, s = m.get("flag"), self._state()
        if flag is None:
            return {"have": have, "on": None, "kind": "party",
                    "source": "key item, but its flag did not decode from the ROM: " + "; ".join(m.get("evidence", []))}
        if not s.flags:
            return {"have": have, "on": None, "kind": "party", "source": f"flag {flag:#x}, but sb1.flags is not readable"}
        return {"have": have, "on": s.flag(flag), "kind": "party",
                "source": f"flag {flag:#x} (I_EXP_SHARE_FLAG, decoded from the item's use function)"}

    def set_exp_share(self, on: bool) -> dict:
        """Use the key-item Exp. Share from the bag until it is ``on``, read back from its flag; when the flag cannot
        be read, from the game's "turned on" / "turned off" text (then at most two uses: the first text shows which
        way it went)."""
        on = bool(on)
        goal = {"type": "set_exp_share", "on": on}
        s, info = self._state(), self.exp_share()

        def refuse(status, reason, hint=None):
            return {**goal_result(status, goal, reason, 0, s, hint), "exp_share": info}

        if info["kind"] == "held":
            return refuse("failed", "not_toggleable", "this ROM's Exp. Share is a held item: give_item it to a party "
                                                      "Pokemon (on) or take_item it back (off)")
        rec = self._exp_share_rec()
        if info["kind"] == "none" or rec is None or not info["have"]:
            return refuse("failed", "no_exp_share", "no Exp. Share in the bag (nothing pressed)")
        if info["on"] is not None and info["on"] == on:
            return refuse("done", "already")
        name, texts = rec["name"], []

        def said() -> bool | None:
            t = texts[-1] if texts else ""
            return True if "turned on" in t else False if "turned off" in t else None

        def body(d, res):
            for _ in range(1 if info["on"] is not None else 2):
                self._open_item_menu(d, rec, name, f"use {name}")
                d.wait(lambda: "turned o" in d.message(), 12)
                texts.append(d.message())
                if not d.back_to_overworld():
                    return res("failed", "not_closed", hint=f"used {name}, but the bag did not close with B: close it by hand",
                               texts=texts)
                if said() is not (not on):
                    break                       # used twice only to undo a use whose text went the wrong way
            now = self.exp_share()
            got = now["on"] if now["on"] is not None else said()
            if got is not on:
                return res("failed", "unverified", self._state(), f"used {name} {len(texts)}x but read back on={now['on']}, "
                           f"game text {texts!r}: not on={on}", exp_share=now, texts=texts)
            return res("done", "toggled", self._state(), exp_share=now, texts=texts,
                       verified_by="flag" if now["on"] is not None else "text")

        return self._menu_run(goal, s, body, item=name)
