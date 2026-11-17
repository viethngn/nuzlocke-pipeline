"""fish: use a rod from the Key Items pocket (bag path, USE), face water first, handle the bite by its text.

Texts (expansion's fishing task): "Oh! A bite!" must be answered with A within a short window, so the wait
polls the message buffer every frame; "Landed a Pokémon!" leads into the battle; "Not even a nibble..." and
"It got away..." end the cast (A only to advance that plain text). A rod is never assumed to be registered.
Marked live_verified: false in `nuz doctor` until a real rod has been used once (the save has no rod yet).
"""
from __future__ import annotations

from pipeline.exec.menus import MenuError
from pipeline.exec.navigator import _DIRS
from pipeline.exec.result import goal_result
from pipeline.world import behaviors as B

RODS = {"old_rod": "Old Rod", "good_rod": "Good Rod", "super_rod": "Super Rod"}
BEST_FIRST = ("super_rod", "good_rod", "old_rod")
BITE, ON_HOOK = "a bite", ("on the hook", "landed a")
NO_BITE = (("not even a nibble", "no_nibble"), ("got away", "got_away"))
CAST_FRAMES = 900                  # polls (one emulator frame each) between USE and the end of a cast
TURN_HOLD, TURN_RELEASE = 2, 8


def rod_key(name: str | None) -> str | None:
    n = (name or "").lower().replace(" ", "_").replace("-", "_")
    if n in ("rod", "fishing", "fish", "best", "any"):
        return "rod"
    if not n.endswith("_rod"):
        n += "_rod"
    return n if n in RODS else None


class FishingMixin:
    """Expects Executor's client, profile, rom, world_cache, menus, _state, _tap, _read_bag, _open_item_menu."""

    def _rod_in_bag(self, key: str):
        """(item record or None, bag state): the best rod for key 'rod'."""
        bag = self._read_bag()
        rows = bag.get("Key Items")
        if not isinstance(rows, list):
            return None, "not_discovered"
        names = {r["name"] for r in rows}
        for k in (BEST_FIRST if key == "rod" else (key,)):
            if RODS[k] in names:
                rec, _ = self._find_item(RODS[k])
                return (rec, "ok") if rec else (None, "no_rod")
        return None, "no_rod"

    def _water_facing(self, s) -> tuple[str | None, str]:
        """(direction to face, why). The direction faces an adjacent surfable-water tile; None when there is none."""
        world = self.world_cache.get(self.client, self.profile, self.rom, s)

        def water(d):
            dx, dy, _ = _DIRS[d]
            x, y = s.x + dx, s.y + dy
            return world.in_bounds(x, y) and B.is_water(world.behavior(x, y))

        if s.facing in _DIRS and water(s.facing):
            return s.facing, "facing"
        for d in _DIRS:
            if water(d):
                return d, "adjacent"
        return None, "none"

    def fish(self, rod: str = "rod") -> dict:
        goal = {"type": "fish", "rod": rod}
        s = self._state()
        presses0 = self.menus.presses

        def res(status, reason, st=None, hint=None, **extra):
            out = goal_result(status, goal, reason, self.menus.presses - presses0, st or s, hint)
            out.update(extra)
            return out

        key = rod_key(rod)
        if key is None:
            return res("failed", "bad_rod", hint="rod is old_rod, good_rod, super_rod or rod (the best you carry)")
        if s.mode != "overworld":
            return res("failed", "not_in_overworld")
        try:
            self.menus.check()
        except MenuError as e:
            return res("failed", e.reason, hint=e.hint)
        if self._is_surfing(s):
            return res("failed", "surfing", hint="get ashore first: the rod is used from land (nothing pressed)")
        rec, why = self._rod_in_bag(key)
        if rec is None:
            hint = {"not_discovered": "the Key Items pocket is not discovered for this ROM (run battle_bag / bag); "
                                      "nothing pressed",
                    "no_rod": f"no {RODS.get(key, 'rod')} in the Key Items pocket (nothing pressed)"}[why]
            return res("failed", "not_discovered" if why == "not_discovered" else "no_rod", hint=hint)
        pocket_unverified = bool((self.profile.layouts.get("Bag") or {}).get("pockets", {}).get("Key Items", {})
                                 .get("named_by") != "contents")
        face, how = self._water_facing(s)
        if face is None:
            return res("failed", "no_water", hint="no surfable water next to you: walk_to a shore tile first (nothing pressed)")
        name = rec["name"]
        method = next(k for k, v in RODS.items() if v == name)
        extra = {"method": method, "rod_item": name, **({"pocket_unverified": True} if pocket_unverified else {})}
        if how != "facing":
            self._tap(face.capitalize(), TURN_HOLD, TURN_RELEASE)       # water is not walkable on foot: this only turns
            self.client.advance(20)
            st = self._state()
            if st.facing != face or (st.x, st.y) != (s.x, s.y):
                return res("failed", "not_facing_water", st, f"could not turn to face the water ({st.facing})", **extra)

        d = self.menus

        def body():
            self._open_item_menu(d, rec, name, f"use {name}")
            return self._watch_cast(d, res, extra)

        try:
            return body()
        except MenuError as e:
            back = d.back_to_overworld() if d.presses > presses0 else True
            return res("failed" if e.reason in ("not_discovered", "entry_not_found") else "interrupted", e.reason,
                       self._state(), e.hint + ("" if back else " (could not close the menu with B)"), **extra)

    def _watch_cast(self, d, res, extra: dict) -> dict:
        """After USE: poll every frame. A once on the bite text; the plain end texts advance with A; a battle ends it."""
        bitten = False
        for i in range(CAST_FRAMES):
            msg = d.message()
            if BITE in msg and not bitten:
                self._tap("A", 2, 1)                    # inside the bite window
                bitten = True
            elif any(w in msg for w in ON_HOOK):
                pass
            else:
                for text, why in NO_BITE:
                    if text in msg:
                        end = self._end_cast(d)
                        return res("done", "no_bite", self._state(), msg, cast=why, bite=bitten, **extra) if end else \
                            res("interrupted", "menu_desync", self._state(), "the end text did not close", **extra)
            if i % 4 == 3 and self._state().mode == "battle":
                return res("done", "battle", self._state(), "a wild battle started", bite=True, **extra)
            self.client.advance(1)
        return res("interrupted", "timeout", self._state(), f"no bite text and no battle after {CAST_FRAMES} frames", **extra)

    def _end_cast(self, d) -> bool:
        """Advance the 'no bite' text with A (only while that text shows) until the overworld is free again."""
        for _ in range(12):
            msg = d.message()
            if d.screen() == "overworld" and not any(t in msg for t, _ in NO_BITE):
                return True
            if any(t in msg for t, _ in NO_BITE):
                self._tap("A", 4, 20)
            self.client.advance(20)
        return d.screen() == "overworld"
