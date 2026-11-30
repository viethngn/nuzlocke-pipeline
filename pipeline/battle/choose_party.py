"""`choose_party`: the party screen a battle beside a partner opens first (pokeemerald-expansion 1.9.3
`ChooseHalfPartyForBattle`, src/script_pokemon_util.c; the Mossdeep Space Center script calls it before
`multi_2_vs_2 ... PARTNER_STEVEN`). The player picks who fights, in order: the first picked leads.

What 1.9.3 does there (src/party_menu.c): the menu is PARTY_MENU_TYPE_CHOOSE_HALF in the single layout; its cursor
ring is slots 0..n-1, CONFIRM (6), CANCEL (7) (`UpdatePartySelectionSingleLayout`), where every other party menu goes
from the last slot straight to CANCEL. A slot's submenu is ENTER / SUMMARY / CANCEL, or NO ENTRY / SUMMARY / CANCEL
for a slot already picked (`sPartyMenuAction_EnterSummaryCancel`). ENTER appends the slot to gSelectedOrderFromParty
and, on the third pick, moves the cursor to CONFIRM (`CursorCb_Enter`); a fourth gives "No more than 3"; NO ENTRY
removes the slot. A on CONFIRM closes the menu with at least one pick (facility MULTI_OR_EREADER: 1 to 3), else
prints that one is needed. B (or A on CANCEL) asks "Cancel the battle?": the script then reloads the party and goes
back to Steven's question. This tool never presses B or CANCEL.

Nothing is pressed on a guess: every key is read back (gPartyMenuCursor, sMenu), A only with the cursor on the
intended slot (checked by personality) or entry (checked by its text). Anything unexpected stops with nothing more
pressed; the result says what was picked so far.
"""

from __future__ import annotations

from pipeline.battle import seats
from pipeline.battle.actor import Call
from pipeline.battle.switch import SETTLE_FRAMES
from pipeline.dev import DevError, require_test_run

CONFIRM, CANCEL = 6, 7
PICKS = 3                   # 1.9.3 GetMaxBattleEntries for this screen; CONFIRM accepts 1 to PICKS


def _res(call: Call, actor, status: str, reason: str, hint: str | None = None, **extra) -> dict:
    scr = actor._screen()
    out = {"status": status, "goal": call.goal, "reason": reason, "steps": call.steps,
           "state_summary": {"mode": scr.mode, "text": scr.all_text}, "new_events": []}
    if hint:
        out["hint"] = hint
    return {**out, **extra}


def _cursor_to(actor, call: Call, idx: int, ring: list[int]) -> bool:
    """Up/Down the shorter way round `ring` until the cursor is `idx`; every press must land on the next ring entry."""
    for _ in range(len(ring)):
        cur = actor._pm_view().cursor
        if cur == idx:
            return True
        if cur not in ring:
            return False
        fwd = (ring.index(idx) - ring.index(cur)) % len(ring)
        step = 1 if fwd <= len(ring) - fwd else -1
        actor._tap(call, "Down" if step == 1 else "Up", 4, 8)
        actor._wait(call, 24)
        if actor._pm_view().cursor != ring[(ring.index(cur) + step) % len(ring)]:
            return False
    return actor._pm_view().cursor == idx


def _poll(actor, call: Call, pred, tries: int = 12):
    for _ in range(tries):
        actor._wait(call, 10)
        v = actor._pm_view()
        if pred(v):
            return v
    return None


def choose_party(actor, slots: list[int], reason: str = "") -> dict:
    """Pick `slots` (1 to 3 party slots counted from 1 here, the MCP converting the player's index counted from 0; in order: the first leads) on the choose-half party screen, then CONFIRM."""
    call = Call(goal={"type": "choose_party", "slots": slots, "reason": reason})
    chosen: list[dict] = []

    def fail(why, hint):
        return _res(call, actor, "failed", why, hint, chosen=chosen)

    if not seats.PARTNER_BATTLES_SUPPORTED:
        try:
            require_test_run(actor.profile.rom_id)
        except DevError as e:
            return fail("not_live_checked", f"choose_party is not live-checked yet, so it only runs on a test run "
                                            f"({e}); nothing was pressed: call ask_user")
    if (not isinstance(slots, list) or not 1 <= len(slots) <= PICKS or len(set(slots)) != len(slots)
            or not all(isinstance(s, int) and not isinstance(s, bool) for s in slots)):
        return fail("bad_action", f"slots must be 1 to {PICKS} different party slots (counted from 0, 0-5, or nicknames), in the order they fight; "
                                  "nothing was pressed")
    if miss := actor._switch_missing():
        return fail("not_discovered", f"the party menu is not discovered for this ROM ({', '.join(miss)}); "
                                      "nothing was pressed")
    if actor._screen().mode != "party_menu":
        return fail("not_choose_screen", "the party screen is not open; nothing was pressed")
    party = actor._party()
    for s in slots:
        m = party[s - 1] if 1 <= s <= len(party) else None
        if m is None or m.is_egg or m.hp <= 0:
            return fail("illegal_action", f"slot {s - 1} cannot fight (empty, unreadable, an Egg or 0 HP); nothing was pressed")
    n = len(party)
    ring = [*range(n), CONFIRM, CANCEL]
    # shortcut: fixed settle, no input-ready signal discovered; upgrade if one is found
    actor._wait(call, SETTLE_FRAMES)
    if actor._pm_view().sub:
        return fail("menu_desync", "a party submenu is already open; nothing was pressed")

    # identify the screen: Down from the last slot reads CONFIRM here, CANCEL on any other party menu
    if not _cursor_to(actor, call, n - 1, ring):
        return fail("menu_desync", "the party cursor did not follow the keys; A was not pressed")
    actor._tap(call, "Down", 4, 8)
    actor._wait(call, 24)
    cur = actor._pm_view().cursor
    if cur == CANCEL:
        actor._tap(call, "Up", 4, 8)
        actor._wait(call, 24)
        return fail("not_choose_screen", "this party menu has no CONFIRM: it is not the screen that picks who fights; "
                                         "the cursor was put back, nothing else was pressed")
    if cur != CONFIRM:
        return fail("menu_desync", f"the cursor went to {cur} below the last slot; A was not pressed")

    for s in slots:
        idx, m = s - 1, party[s - 1]
        if not _cursor_to(actor, call, idx, ring) or not actor._cursor_is(m.personality, idx):
            return fail("menu_desync", f"the cursor is not on slot {s - 1} ({m.nickname}, checked by personality); "
                                       "A was not pressed")
        actor._tap(call, "A")
        v = _poll(actor, call, lambda v: v.sub)
        if v is None:
            return fail("menu_desync", f"no submenu after A on slot {s - 1}; nothing further was pressed")
        if "ENTER" not in v.texts:
            return fail("no_enter", f"slot {s - 1}'s submenu is {v.texts}, without ENTER (NO ENTRY means the game already "
                                    "holds it as picked, e.g. from an earlier call); the submenu is still open, nothing "
                                    "further was pressed: call ask_user")
        if not actor._cursor_is(m.personality, idx) or actor._sub_cursor_to(call, v.texts.index("ENTER"), len(v.texts)):
            return fail("menu_desync", f"the submenu cursor did not reach ENTER for slot {s - 1}; A was not pressed")
        actor._tap(call, "A")
        if _poll(actor, call, lambda v: not v.sub) is None:
            return fail("menu_desync", f"the submenu is still open after A on ENTER for slot {s - 1}; nothing further "
                                       "was pressed")
        if "no more than" in actor._screen().vartext.lower():
            return fail("too_many", f"the game refused slot {s - 1}: it already holds {PICKS} picks (from an earlier "
                                    "call); nothing further was pressed: call ask_user")
        chosen.append({"slot": s, "nickname": m.nickname, "personality": m.personality})

    # after the third pick the game already moved the cursor to CONFIRM; with fewer it stays on the last pick
    if not _cursor_to(actor, call, CONFIRM, ring):
        return fail("menu_desync", "the cursor did not reach CONFIRM; A was not pressed")
    actor._tap(call, "A")
    if actor._await(call, lambda scr: scr.mode != "party_menu", 300) is None:
        return fail("menu_desync", "the party screen is still open after A on CONFIRM; nothing further was pressed")
    return _res(call, actor, "done", "chosen", chosen=chosen,
                party_event={"type": "party_chosen", "slots": list(slots),
                             "personalities": [c["personality"] for c in chosen]})
