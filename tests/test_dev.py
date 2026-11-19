"""`nuz dev` cheats: refused outside an active pipeline-tests run; bag slot / money / heal writes against a fake client."""
import json
import struct

import pytest

from pipeline import dev
from pipeline.launch import launch
from pipeline.rom.profile import Profile, Symbol

SB1, SB2, PTR1, PTR2, KEY_OFF, MONEY_OFF = 0x02001000, 0x02008000, 0x03000000, 0x03000004, 0xAC, 0x490
KEY, TBL, PARTY, COUNT = 0xC110_BEEF, 0x02030000, 0x02024000, 0x02023FFD
ITEMS = {"1": {"id": 1, "name": "Poké Ball", "pocket": "Poké Balls"}, "13": {"id": 13, "name": "Potion", "pocket": "Items"},
         "200": {"id": 200, "name": "Old Rod", "pocket": "Key Items"}}
POCKETS = {"Items": 0x10, "Poké Balls": 0x50, "Key Items": 0x90}     # SaveBlock1 offsets; 4 slots each in the fake


class Client:
    def __init__(self):
        self.mem = {}
        self.put(PTR1, struct.pack("<I", SB1))
        self.put(PTR2, struct.pack("<I", SB2))
        self.put(SB2 + KEY_OFF, struct.pack("<I", KEY))
        self.put(SB1 + MONEY_OFF, struct.pack("<I", 3000 ^ KEY))
        for i, (n, off) in enumerate(POCKETS.items()):
            self.put(TBL + 8 * i, struct.pack("<IB3x", SB1 + off, 4))
            for s in range(4):
                self.put(SB1 + off + 4 * s, struct.pack("<HH", 0, KEY & 0xFFFF))      # empty slots: id 0, qty field = key
        self.put(COUNT, bytes([2]))
        for i, (hp, mx) in enumerate(((5, 20), (1, 12))):
            self.put(PARTY + 100 * i + 0x56, struct.pack("<HH", hp, mx))
            self.put(PARTY + 100 * i + 0x50, struct.pack("<I", 7))
        self.writes = []

    def put(self, a, b):
        for i, v in enumerate(b):
            self.mem[a + i] = v

    def read(self, a, n):
        return bytes(self.mem.get(a + i, 0) for i in range(n))

    def read_many(self, rs):
        return [self.read(a, n) for a, n in rs]

    def write(self, a, b):
        self.writes.append((a, b))
        self.put(a, b)


def profile():
    s = {"gSaveBlock1Ptr": Symbol(PTR1, 4, ["t"]), "gSaveBlock2Ptr": Symbol(PTR2, 4, ["t"]),
         "sb2.encryptionKey": Symbol(KEY_OFF, 4, ["t"]), "sb1.money": Symbol(MONEY_OFF, 4, ["t"]),
         "gBagPockets": Symbol(TBL, 24, ["t"]), "gPlayerParty": Symbol(PARTY, 600, ["t"]),
         "gPlayerPartyCount": Symbol(COUNT, 1, ["t"])}
    pk = {n: {"index": i, "offset": off, "slots": 4} for i, (n, off) in enumerate(POCKETS.items())}
    return Profile(rom_id="t", sha1="", base="x", layout="expansion", symbols=s, mode_signatures={}, layouts={"Bag": {"pockets": pk}})


def test_give_item_uses_an_empty_slot_then_grows_the_stack_and_verifies():
    c, p = Client(), profile()
    r = dev.give_item(c, p, ITEMS, "poké ball", 10)
    assert r == {"item": "Poké Ball", "item_id": 1, "pocket": "Poké Balls", "slot": 0, "qty": 10}
    assert c.read(SB1 + 0x50, 4) == struct.pack("<HH", 1, 10 ^ (KEY & 0xFFFF))
    r = dev.give_item(c, p, ITEMS, "Poké Ball", 5)
    assert r["slot"] == 0 and r["qty"] == 15
    assert dev.give_item(c, p, ITEMS, "Old Rod", 1)["pocket"] == "Key Items"


def test_give_item_refuses_unknown_items_bad_quantities_and_a_full_pocket():
    c, p = Client(), profile()
    with pytest.raises(dev.DevError, match="unknown item"):
        dev.give_item(c, p, ITEMS, "Potiin", 1)
    with pytest.raises(dev.DevError, match="quantity"):
        dev.give_item(c, p, ITEMS, "Potion", 0)
    for s in range(4):
        c.put(SB1 + 0x10 + 4 * s, struct.pack("<HH", 13 + s, 1 ^ (KEY & 0xFFFF)))
    c.put(SB1 + 0x10, struct.pack("<HH", 14, 1 ^ (KEY & 0xFFFF)))
    with pytest.raises(dev.DevError, match="full"):
        dev.give_item(c, p, ITEMS, "Potion", 1)


def test_set_money_xors_the_full_key_and_verifies():
    c, p = Client(), profile()
    r = dev.set_money(c, p, 50000)
    assert r == {"money_before": 3000, "money": 50000}
    assert struct.unpack("<I", c.read(SB1 + MONEY_OFF, 4))[0] == 50000 ^ KEY
    with pytest.raises(dev.DevError):
        dev.set_money(c, p, 10_000_000)


def test_heal_party_sets_full_hp_and_clears_status():
    c, p = Client(), profile()
    assert dev.heal_party(c, p) == {"healed": 2}
    assert struct.unpack("<H", c.read(PARTY + 0x56, 2))[0] == 20 and struct.unpack("<H", c.read(PARTY + 100 + 0x56, 2))[0] == 12
    assert c.read(PARTY + 0x50, 4) == bytes(4)


@pytest.fixture
def session(tmp_path, monkeypatch):
    from pipeline import paths
    monkeypatch.setattr(launch, "SESSION", tmp_path / "session.json")
    monkeypatch.setattr(paths, "ROMS", tmp_path / "roms")

    def make(story, status, run_id="r1", rom="rom1"):
        d = tmp_path / "roms" / rom / "runs" / run_id
        d.mkdir(parents=True, exist_ok=True)
        (d / "run.json").write_text(json.dumps({"story": story, "status": status}))
        launch.SESSION.write_text(json.dumps({"rom_id": rom, "run_id": run_id}))
        return d
    return make


def test_cheats_only_in_an_active_pipeline_tests_run(session):
    session("main-story", "active")
    with pytest.raises(dev.DevError, match="real runs never cheat"):
        dev.require_test_run("rom1")
    session("pipeline-tests", "abandoned")
    with pytest.raises(dev.DevError):
        dev.require_test_run("rom1")
    d = session("pipeline-tests", "active")
    assert dev.require_test_run("rom1").dir == d
    with pytest.raises(dev.DevError, match="not other"):
        dev.require_test_run("other")


def test_an_unknown_rom_id_says_so_not_wrong_run(session, capsys):
    """`nuz dev give-item "Rare Candy" 8` (rom id forgotten) names the bad ROM id and the usage."""
    import argparse
    from pipeline import cli
    session("pipeline-tests", "active")
    for ns, usage in ((argparse.Namespace(rom_id="Rare Candy", dev_cmd="give-item", item="8", qty=1), "<rom-id> <item> <qty>"),
                      (argparse.Namespace(rom_id="5000", dev_cmd="set-money", amount=1), "<rom-id> <amount>"),
                      (argparse.Namespace(rom_id="x", dev_cmd="heal-party"), "<rom-id>)")):
        assert cli.cmd_dev(ns) == 1
        out = capsys.readouterr().out
        assert f"unknown ROM id {ns.rom_id!r} (usage: nuz dev {ns.dev_cmd} {usage}" in out


def test_no_session_refuses(tmp_path, monkeypatch):
    monkeypatch.setattr(launch, "SESSION", tmp_path / "none.json")
    with pytest.raises(dev.DevError, match="no active run"):
        dev.require_test_run("rom1")


def test_a_cheat_is_logged_as_a_user_event(session):
    d = session("pipeline-tests", "active")
    run = dev.require_test_run("rom1")
    eid = dev.log_cheat(run, "give-item", {"item": "Potion", "qty": 5})
    ev = json.loads((d / "events.jsonl").read_text().splitlines()[-1])
    assert ev["id"] == eid and ev["type"] == "cheat" and ev["source"] == "user" and ev["data"]["item"] == "Potion"


def test_cheats_are_not_an_mcp_tool():
    from pipeline import mcp_server
    names = {t.name for t in mcp_server.mcp._tool_manager.list_tools()}
    assert not any("cheat" in n or n in ("give_item_cheat", "set_money", "heal_party") for n in names)


def test_give_item_verifies_the_written_slot():
    c, p = Client(), profile()
    c.write = lambda a, b: c.writes.append((a, b))          # the write does not stick
    with pytest.raises(dev.DevError, match="slot 0") as e:
        dev.give_item(c, p, ITEMS, "Potion", 3)
    assert e.value.data["slot"] == 0 and e.value.data["qty"] == 3


def test_a_failed_verification_is_still_logged(session, monkeypatch):
    import argparse
    from pipeline import cli
    from pipeline.emu import client as emu
    d = session("pipeline-tests", "active")
    monkeypatch.setattr(emu, "EmuClient", lambda: None)
    monkeypatch.setattr("pipeline.rom.profile.load_profile", lambda r: None)
    def boom(*a, **k):
        raise dev.DevError("verification failed: money reads 1, wrote 2", {"money": 1})
    monkeypatch.setattr(dev, "set_money", boom)
    assert cli.cmd_dev(argparse.Namespace(rom_id="rom1", dev_cmd="set-money", amount=2)) == 1
    ev = json.loads((d / "events.jsonl").read_text().splitlines()[-1])
    assert ev["type"] == "cheat" and ev["data"]["verified"] is False and "verification failed" in ev["data"]["error"]


def _cmd_dev_with_a_bridge_that_breaks_after_one_write(monkeypatch):
    import argparse
    from pipeline import cli
    from pipeline.emu import client as emu
    c = Client()
    real_write = c.write

    def write(a, b):
        if c.writes:
            raise emu.BridgeError("bridge closed")
        real_write(a, b)
    c.write = write
    monkeypatch.setattr(emu, "EmuClient", lambda: c)
    monkeypatch.setattr("pipeline.rom.profile.load_profile", lambda r: profile())
    return c, cli.cmd_dev(argparse.Namespace(rom_id="rom1", dev_cmd="heal-party"))


def test_a_bridge_error_after_a_write_is_still_logged(session, monkeypatch):
    d = session("pipeline-tests", "active")
    c, code = _cmd_dev_with_a_bridge_that_breaks_after_one_write(monkeypatch)
    assert code != 0 and len(c.writes) == 1
    evs = [json.loads(line) for line in (d / "events.jsonl").read_text().splitlines()]
    cheats = [e for e in evs if e["type"] == "cheat"]
    assert len(cheats) == 1
    data = cheats[0]["data"]
    assert data["what"] == "heal-party" and data["verified"] is False and data["maybe_written"] is True
    assert data["error"] == "BridgeError: bridge closed"


def test_a_real_run_still_refuses_with_no_write_and_no_event(session, monkeypatch):
    d = session("main-story", "active")
    c, code = _cmd_dev_with_a_bridge_that_breaks_after_one_write(monkeypatch)
    assert code == 1 and c.writes == [] and not (d / "events.jsonl").exists()
