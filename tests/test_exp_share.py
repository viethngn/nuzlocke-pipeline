"""exp_share / set_exp_share against the simulated bag of tests/test_use_item.py, and the ROM decoder of the flag."""
import struct
from types import SimpleNamespace as NS

from pipeline.rom.extract.items import find_exp_share
from pipeline.world.rom_image import ROM_BASE, RomImage
from tests import test_use_item as tu

ES = 461
ITEMS = {**tu.ITEMS, ES: {"id": ES, "name": "Exp. Share", "pocket": "Items", "field_use": 2, "importance": 0}}
PARTY_ES = {"kind": "party", "item": ES, "flag": 0x20, "evidence": []}


class EsGame(tu.UseGame):
    """USE on the Exp. Share toggles flag 0x20 and prints the game's text (item_use.c ItemUseOutOfBattle_ExpShare)."""

    def __init__(self, on=False, sticks=False, **kw):
        super().__init__(bag={0: [ES]}, **kw)
        self.es_on, self.sticks, self.uses = on, sticks, 0

    def ctx_pocket(self):
        return "Key Items"                  # its menu: USE REGISTER / (blank) CANCEL, in the bag's buffer

    def on_ctx(self, k):
        if k == "A" and self.cur == 0 and self.item == ES:
            self.msg = f"The Exp. Share has been turned {'off' if self.es_on else 'on'}."
            self.es_on = self.es_on if self.sticks else not self.es_on
            self.uses += 1
            self.screen = "bag"
            return
        super().on_ctx(k)


def make_exec(g, mech=PARTY_ES, flags=True):
    ex = tu.make_exec(g)
    if mech is not None:
        ex.profile.mechanics["exp_share"] = mech

    def read(c, p):
        st = tu.state(g)
        if flags:
            st.flags = bytes([0, 0, 0, 0, 1 if g.es_on else 0])
        return st
    ex._read = read
    ex._items_cache = ITEMS
    ex._read_bag = lambda: {"Items": [{"id": i, "name": ITEMS[i]["name"], "qty": 1} for i in g.bag.get(0, [])],
                            "Poké Balls": [], "TM/HM": []}
    return ex


def test_party_kind_reads_the_flag_and_presses_nothing():
    g = EsGame(on=True)
    assert make_exec(g).exp_share() == {"have": True, "on": True, "kind": "party",
                                         "source": "flag 0x20 (I_EXP_SHARE_FLAG, decoded from the item's use function)"}
    assert g.log == []


def test_already_on_presses_nothing():
    g = EsGame(on=True)
    r = make_exec(g).set_exp_share(True)
    assert (r["status"], r["reason"]) == ("done", "already") and g.log == []


def test_toggled_on_is_read_back_from_the_flag():
    g = EsGame(on=False)
    r = make_exec(g).set_exp_share(True)
    assert (r["status"], r["reason"], r["verified_by"]) == ("done", "toggled", "flag")
    assert r["exp_share"]["on"] is True and g.uses == 1 and g.screen == "over" and g.bad == []
    assert "turned on" in r["texts"][0]


def test_toggle_whose_flag_does_not_change_is_unverified():
    g = EsGame(on=False, sticks=True)
    r = make_exec(g).set_exp_share(True)
    assert (r["status"], r["reason"]) == ("failed", "unverified") and r["exp_share"]["on"] is False


def test_unreadable_flag_uses_the_text_and_undoes_a_wrong_way_use():
    g = EsGame(on=True)                                  # on, but the pipeline cannot read it: the first use turns it off
    ex = make_exec(g, flags=False)
    assert ex.exp_share()["on"] is None
    r = ex.set_exp_share(True)
    assert (r["status"], r["reason"], r["verified_by"]) == ("done", "toggled", "text")
    assert g.uses == 2 and g.es_on is True


def test_unreadable_flag_and_no_text_is_unverified():
    g = EsGame(on=False)
    g.on_ctx = lambda k: (setattr(g, "screen", "bag"), setattr(g, "msg", "There's a time and place for everything.")) if k == "A" else tu.UseGame.on_ctx(g, k)
    r = make_exec(g, flags=False).set_exp_share(True)
    assert (r["status"], r["reason"]) == ("failed", "unverified")


def test_no_exp_share_in_the_bag():
    g = EsGame()
    g.bag = {0: [28]}
    r = make_exec(g).set_exp_share(True)
    assert (r["status"], r["reason"]) == ("failed", "no_exp_share") and g.log == []
    assert r["exp_share"]["have"] is False


def test_held_kind_is_not_toggleable():
    g = EsGame()
    g.party[0]["held"] = ES
    g.bag = {0: [28]}                                     # the only one is held
    ex = make_exec(g, mech={"kind": "held", "item": ES, "flag": None})
    info = ex.exp_share()
    assert (info["kind"], info["on"], info["have"]) == ("held", True, True)
    r = ex.set_exp_share(False)
    assert (r["status"], r["reason"]) == ("failed", "not_toggleable") and "take_item" in r["hint"] and g.log == []


def test_none_and_unknown_kinds():
    g = EsGame()
    assert make_exec(g, mech={"kind": "none"}).exp_share() == {
        "have": False, "on": None, "kind": "none", "source": "this ROM has no Exp. Share item"}
    r = make_exec(g, mech={"kind": "none"}).set_exp_share(True)
    assert (r["status"], r["reason"]) == ("failed", "no_exp_share")
    info = make_exec(EsGame(), mech=None).exp_share()
    assert info["kind"] == "unknown" and info["on"] is None and "nuz extract" in info["source"]


# -- the ROM decoder ---------------------------------------------------------------------------

def _bl(at: int, target: int) -> bytes:
    off = (target - (at + 4)) >> 1
    return struct.pack("<HH", 0xF000 | (off >> 11) & 0x7FF, 0xF800 | off & 0x7FF)


def _rom(flag_movs: int = 0x20, toggle_movs: int = 0x20) -> RomImage:
    rom = bytearray(0x1000)
    fn, gen6, get, toggle, se = 0x100, 0x200, 0x300, 0x340, 0x380   # offsets; the code is the 1.9.3 shape
    code = (struct.pack("<H", 0xB510) + _bl(fn + 2, gen6)                                 # push; bl IsGen6ExpShareEnabled
            + struct.pack("<H", 0x2003) + _bl(fn + 8, se)                                 # movs r0,#3; bl PlaySE
            + struct.pack("<H", 0x2000 | toggle_movs) + _bl(fn + 14, toggle)              # movs r0,#flag; bl FlagToggle
            + struct.pack("<HHH", 0xBC10, 0xBC01, 0x4700))                                # pop; pop; bx r0
    rom[fn:fn + len(code)] = code
    body = struct.pack("<HH", 0xB500, 0x2000 | flag_movs) + _bl(gen6 + 4, get) + struct.pack("<HH", 0xBC02, 0x4708)
    rom[gen6:gen6 + len(body)] = body
    return RomImage.from_bytes(bytes(rom))


def _tables(pocket=5, present=True):
    item = NS(pocket=pocket, field_use_func=ROM_BASE + 0x101)
    return NS(item_id=lambda n: ES if present and n == "Exp. Share" else None, item=lambda i: item)


def test_decoder_finds_the_flag_of_a_key_item_exp_share():
    out = find_exp_share(_rom(), _tables())
    assert (out["kind"], out["item"], out["flag"]) == ("party", ES, 0x20)
    assert "FlagGet(0x20)" in out["evidence"][0]


def test_decoder_flag_unknown_when_the_two_calls_disagree():
    out = find_exp_share(_rom(toggle_movs=0x21), _tables())
    assert (out["kind"], out["flag"]) == ("party", None)


def test_decoder_held_and_none():
    assert find_exp_share(_rom(), _tables(pocket=1))["kind"] == "held"
    assert find_exp_share(_rom(), _tables(present=False))["kind"] == "none"
