"""fish: use a rod from the Key Items pocket (bag path, USE), face water first, handle the bite by its text.

Texts (expansion's fishing task): "Oh! A bite!" is answered with A as soon as it is read; the bite delay varies and
the text stays answerable (live 622/629), so a bite the reader missed gets one A after the full cast window while a
message still holds the controls; "Landed a Pokémon!" leads into the battle; "Not even a nibble..." and
"It got away..." end the cast (A only to advance that plain text). A rod is never assumed to be registered.
Marked live_verified: false in `nuz doctor` until a real rod has been used once (the save has no rod yet).
"""
from __future__ import annotations

from pipeline.exec.menus import BRIDGE_ERRORS, MenuError
from pipeline.exec.navigator import _DIRS
from pipeline.exec.result import goal_result
from pipeline.state.reader import EWRAM_END, EWRAM_START
from pipeline.world import behaviors as B

RODS = {"old_rod": "Old Rod", "good_rod": "Good Rod", "super_rod": "Super Rod"}
BEST_FIRST = ("super_rod", "good_rod", "old_rod")
BITE, ON_HOOK = "a bite", ("on the hook", "landed a")
NO_BITE = (("not even a nibble", "no_nibble"), ("got away", "got_away"))
CAST_FRAMES = 1500                 # polls between USE and the end of a cast; a six-round Super Rod cast bites as late as ~1390
TURN_HOLD, TURN_RELEASE = 2, 8
PRINTERS, PRINTER_SIZE = 32, 0x24   # gTextPrinters: one entry per window; the most printers followed in a list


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

    def _printer_ptrs(self):
        import struct
        sym = self.profile.symbols.get("gTextPrinters")
        if sym is None:
            return self._listed_printers()
        raw = self.client.read(sym.addr, PRINTERS * PRINTER_SIZE)
        return tuple(struct.unpack_from("<I", raw, i * PRINTER_SIZE)[0] for i in range(PRINTERS))

    def _listed_printers(self):
        """``_printer_ptrs`` where the printers are a linked list (1.15.2 on: ``sFirstTextPrinter``): the ones alive now in
        list order, then zeros. The game frees a printer when its message ends, so its text goes with it."""
        head, tp = self.profile.symbols.get("sFirstTextPrinter"), self.profile.layouts.get("TextPrinter")
        if head is None or not tp:
            return None
        out, at = [], int.from_bytes(self.client.read(head.addr, 4), "little")
        while len(out) < PRINTERS and at % 4 == 0 and EWRAM_START <= at <= EWRAM_END - tp["next"] - 4:
            raw = self.client.read(at, tp["next"] + 4)
            out.append(int.from_bytes(raw[tp["current_char"]:tp["current_char"] + 4], "little"))
            at = int.from_bytes(raw[tp["next"]:tp["next"] + 4], "little")
        return tuple(out + [0] * (PRINTERS - len(out)))

    def _bite_waits(self) -> bool:
        """The fishing task is at a step that waits for A on "Oh! A bite!" (profile layouts.Fishing; rom/fishing_task.py)."""
        f, tasks = self.profile.layouts.get("Fishing"), self.profile.symbols.get("gTasks")
        if not f or tasks is None:
            return False
        raw, size = self.client.read(tasks.addr, f["tasks"] * f["task_size"]), f["task_size"]
        return any(int.from_bytes(t[:4], "little") == f["task_func"] and t[f["active"]]
                   and int.from_bytes(t[f["step"]:f["step"] + 2], "little") in f["bite_steps"]
                   for t in (raw[i:i + size] for i in range(0, len(raw), size)))

    def _rom_string(self, ptr: int) -> str | None:
        from pipeline.rom.charmap import decode_text
        from pipeline.world.rom_image import ROM_BASE
        if not ROM_BASE <= ptr < ROM_BASE + len(self.rom):
            return None
        start = ptr
        while start > ROM_BASE and ptr - start < 120 and self.rom.u8(start - 1) != 0xFF:
            start -= 1
        return " ".join(decode_text(self.rom.bytes_at(start, 100)).lower().split())

    def _battle_state(self):
        """The state once the foe is loaded (the recorder and the rules engine read the encounter from it)."""
        st = self._state()
        for _ in range(8):
            if getattr(st, "enemy_party", None) or st.mode != "battle":
                break
            self.client.advance(20)
            st = self._state()
        return st

    def _cast_reset(self) -> None:
        self._pp, self._pt = self._printer_ptrs(), ""

    def _cast_text(self, d) -> str:
        """The message being shown while casting. Fishing prints ROM strings straight through the text printer (they never
        reach gStringVar4): ``gTextPrinters`` (stride 0x24) holds each window's current-character pointer into the string.
        The printers keep their last text after it is gone, so only the pointer(s) that CHANGED since the cast began count:
        the message is the string of the printer that moved last. A move to a non-ROM string (the dots, built in RAM)
        clears it, so each later "Oh! A bite!" reads as new. gStringVar4 is the fallback (dialogue uses it).
        With listed printers the bite text has none (it is drawn at once, from the stack): the fishing task's step says it."""
        cur = self._printer_ptrs()
        if cur is None:
            return d.message()
        if "gTextPrinters" not in self.profile.symbols and self._bite_waits():
            return "oh! a bite!"
        prev = getattr(self, "_pp", None) or cur
        if cur != prev:
            self._pt = " ".join(t for i in range(PRINTERS) if cur[i] != prev[i] and (t := self._rom_string(cur[i])))
            self._pp = cur
        return getattr(self, "_pt", "")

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
            return res(*self._not_walkable(s))   # what the screen is and which call fits it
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
        except BRIDGE_ERRORS as e:
            st, hint = d.after_bridge_error(e, d.presses > presses0, self._state)
            return res("interrupted", "bridge_error", st, hint, **extra)

    def _watch_cast(self, d, res, extra: dict) -> dict:
        """After USE: poll every frame. A once per bite text (Good/Super Rod print it again after more dots, and an A in
        the dots cancels the cast); the plain end texts advance with A; a battle ends it."""
        bitten = hooked = answered = False
        last_a = 0
        self._cast_reset()
        for i in range(CAST_FRAMES):
            msg = self._cast_text(d)
            if BITE not in msg:
                answered = False                        # dots (or nothing): the next bite text is a new bite
            if BITE in msg and not answered:
                self._tap("A", 2, 1)                    # inside the bite window
                bitten = answered = True
            elif any(w in msg for w in ON_HOOK):
                if "on the hook" in msg and (not hooked or i - last_a >= 25):   # this ROM waits for A on "A POKéMON's on the hook!"
                    self._tap("A", 4, 10)                       # (a press while it is still printing only speeds it up)
                    hooked, last_a = True, i
            else:
                for text, why in NO_BITE:
                    if text in msg:
                        # a string right after other data in the ROM reads with that data before it
                        said = msg[max(msg.find("it got away"), msg.find("not even a nibble"), 0):]
                        end = self._end_cast(d)
                        if not end and self._state().mode == "battle":       # a later bite replaced the end text
                            return res("done", "battle", self._battle_state(), "a wild battle started", bite=True, **extra)
                        return res("done", "no_bite", self._state(), said, cast=why, bite=bitten, **extra) if end else \
                            res("interrupted", "menu_desync", self._state(), "the end text did not close", **extra)
            if i % 4 == 3 and self._state().mode == "battle":
                return res("done", "battle", self._battle_state(), "a wild battle started", bite=True, **extra)
            self.client.advance(1)
        for i in range(7):                              # a bite the reader missed holds the controls: A it, then A
            if self._state().mode == "battle":          # "on the hook" (and a Good/Super Rod's second bite)
                return res("done", "battle", self._battle_state(), "a wild battle started", bite=True, **extra)
            if d.screen() == "overworld":               # never A on a free overworld: facing water opens the Surf question
                break
            if i == 6:                                  # the 7th pass only looks for the battle after the 6th A
                break
            self._tap("A", 2, 1)
            self.client.advance(25)
        return res("interrupted", "timeout", self._state(), f"no bite text and no battle after {CAST_FRAMES} frames", **extra)

    def _end_cast(self, d) -> bool:
        """Advance the 'no bite' text with A (only while that text shows and the controls are still locked) until the
        overworld is free again. The printer keeps the last text after it is gone, so the screen decides, not the text."""
        free = 0
        for _ in range(16):
            if d.screen() == "overworld":
                free += 1
                if free >= 2:
                    return True
            else:
                free = 0
                if any(t in self._cast_text(d) for t, _ in NO_BITE):
                    self._tap("A", 4, 20)
            self.client.advance(20)
        return d.screen() == "overworld"
