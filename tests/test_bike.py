"""Getting on and off the Mach Bike (D-207): the bag's USE on a key item with no party target, or SELECT when the save
reads it registered; read back from the gPlayerAvatar Mach bit. Against the simulated bag of tests/test_use_item.py."""
from tests import test_use_item as tu
from tests.test_menus import EW, sym

MACH = 707
AVATAR = EW + 0x588C
SB1 = EW + 0x5000                 # the save block 1 the pointer below points at
SB1_PTR = EW + 0x4F00
REG_OFF = 0x496
ITEMS = {**tu.ITEMS, MACH: {"id": MACH, "name": "Mach Bike", "pocket": "Key Items", "field_use": 2, "importance": 1}}
LAY = {"flags_off": 0, "surf_bit": 8, "mach_bike_bit": 0x02, "bike_frame_counter_off": 0x0A}


class BikeGame(tu.UseGame):
    """USE on the Mach Bike (item_use.c ItemUseOutOfBattle_Bike): where cycling is allowed the bag closes and
    GetOnOffBike flips the avatar's Mach bit; elsewhere the game says so and the bag stays open."""

    def __init__(self, riding=False, allowed=True, registered=False, **kw):
        super().__init__(bag={0: [MACH]}, **kw)
        self.riding, self.allowed, self.registered, self.uses = riding, allowed, registered, 0
        self.sync()

    def sync(self):
        super().sync()
        if hasattr(self, "riding"):
            self.ew[AVATAR - EW] = 0x23 if self.riding else 0x21
            self.ew[SB1_PTR - EW:SB1_PTR - EW + 4] = SB1.to_bytes(4, "little")
            self.ew[SB1 + REG_OFF - EW:SB1 + REG_OFF - EW + 2] = (MACH if self.registered else 0).to_bytes(2, "little")

    def ctx_pocket(self):
        return "Key Items"

    def ctx_list(self):     # item_menu.c LoadContextMenu: ACTION_WALK in USE's cell while riding
        return [tu.WALK, 2, tu.DUMMY, 4] if self.riding else super().ctx_list()

    def on_ctx(self, k):
        if k == "A" and self.cur == 0 and self.item == MACH:
            self.uses += 1
            if self.allowed:
                self.riding, self.screen = not self.riding, "over"
            else:
                self.msg = "There's a time and place for everything! But not now."
            return
        super().on_ctx(k)

    def on_over(self, k):
        if k == "Select" and self.registered:
            self.uses += 1
            self.riding = not self.riding
            return
        super().on_over(k)


def make_exec(g, layout=LAY, registered_sym=False):
    ex = tu.make_exec(g)
    ex.profile.symbols["gPlayerAvatar"] = sym(AVATAR, 0x24)
    ex.profile.layouts["PlayerAvatar"] = dict(layout)
    ex.profile.layouts["Bag"]["pockets"]["Key Items"] = ex.profile.layouts["Bag"]["pockets"]["Items"]   # bag index 0
    if registered_sym:
        ex.profile.symbols.update({"gSaveBlock1Ptr": sym(SB1_PTR, 4), "sb1.registeredItem": sym(REG_OFF, 2)})
    ex._items_cache = ITEMS
    ex._read_bag = lambda: {"Key Items": [{"id": i, "name": ITEMS[i]["name"], "qty": 1} for i in g.bag.get(0, [])],
                            "Items": [], "Poké Balls": [], "TM/HM": []}
    return ex


def test_the_bags_use_gets_on_and_off_read_back_from_the_mach_bit():
    g = BikeGame()
    ex = make_exec(g)
    r = ex._use_bike(True)
    assert (r["status"], r["reason"]) == ("done", "got_on") and g.riding and g.uses == 1 and g.screen == "over"
    assert r["bike"]["mach"] is True
    r = ex._use_bike(True)
    assert (r["status"], r["reason"]) == ("done", "already") and g.uses == 1
    r = ex._use_bike(False)
    assert (r["status"], r["reason"]) == ("done", "got_off") and not g.riding and g.uses == 2


def test_riding_the_bags_bike_entry_reads_walk_and_getting_off_chooses_it_by_uses_function():
    """Round 6 live F1: on the bike the menu is [WALK, REGISTER, "", CANCEL]; USE was looked for and not found."""
    g = BikeGame(riding=True)
    ex = make_exec(g)
    r = ex._use_bike(False)
    assert (r["status"], r["reason"]) == ("done", "got_off") and not g.riding and g.uses == 1
    assert g.bad == [] and g.screen == "over"


def test_use_item_on_the_mach_bike_with_no_slot_toggles_it():
    g = BikeGame()
    ex = make_exec(g)
    r = ex.use_item("Mach Bike")
    assert (r["status"], r["reason"]) == ("done", "got_on") and g.riding


def test_where_cycling_is_not_allowed_the_games_words_come_back_and_the_bag_is_closed():
    g = BikeGame(allowed=False)
    ex = make_exec(g)
    r = ex._use_bike(True)
    assert (r["status"], r["reason"]) == ("failed", "bike_refused") and not g.riding
    assert "time and place" in r["hint"] and g.screen == "over"


def test_a_registered_bike_is_ridden_with_select_and_no_menu():
    g = BikeGame(registered=True)
    r = make_exec(g, registered_sym=True)._use_bike(True)
    assert (r["status"], r["reason"]) == ("done", "got_on") and g.riding
    assert [k for k, _s in g.log] == ["Select"]


def test_unmeasured_bike_bits_or_no_bike_refuse_with_nothing_pressed():
    g = BikeGame()
    r = make_exec(g, layout={"flags_off": 0, "surf_bit": 8})._use_bike(True)
    assert (r["status"], r["reason"]) == ("failed", "bike_state_unverified") and g.log == []
    assert "mach_bike_bit" in r["hint"]
    g = BikeGame()
    g.bag = {0: []}
    r = make_exec(g)._use_bike(True)
    assert (r["status"], r["reason"]) == ("failed", "no_mach_bike") and g.log == []
