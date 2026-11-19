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


# --- set-battle-move: gBattleMons[battler] moves/pp, battle copy only ---
GMAIN, BMONS, STRIDE, BATTLE_CB, OW_CB = 0x03002000, 0x02024084, 0x60, 0x08038001, 0x08085001
BLAY = {"species": 0x0, "moves": 0xC, "pp": 0x24}


class Tables:
    MOVES = {1: ("Pound", 35), 33: ("Tackle", 35), 89: ("Earthquake", 10), 57: ("Surf", 15)}

    def __init__(self):
        self._move_ids = {n.lower(): i for i, (n, _) in self.MOVES.items()}

    def move_id(self, name):
        return self._move_ids.get(name.lower())

    def move(self, i):
        from pipeline.rom.tables import Move, TablesError
        if i not in self.MOVES:
            raise TablesError(f"moves id {i} out of range")
        n, pp = self.MOVES[i]
        return Move(i, n, 0, 0, 0, 0, pp)


def battle_client(in_battle=True):
    c = Client()
    c.put(GMAIN + 4, struct.pack("<I", BATTLE_CB if in_battle else OW_CB))
    for b, sp in ((0, 25), (1, 19), (2, 0), (3, 0)):       # right side empty
        a = BMONS + b * STRIDE
        c.put(a, struct.pack("<H", sp))
        if sp:
            c.put(a + BLAY["moves"], struct.pack("<4H", 33, 1, 0, 0))
            c.put(a + BLAY["pp"], bytes([20, 30, 0, 0]))
    c.writes = []
    return c


def battle_profile():
    p = profile()
    p.symbols.update(gMain=Symbol(GMAIN, 8, ["t"]), gBattleMons=Symbol(BMONS, 4 * STRIDE, ["t"]))
    p.mode_signatures.update(battle=BATTLE_CB, overworld=OW_CB)
    p.layouts.update({"BattlePokemon": BLAY, "BattlePokemon.stride": STRIDE})
    return p


def test_set_battle_move_writes_the_battle_copy_and_reads_back():
    c, p = battle_client(), battle_profile()
    r = dev.set_battle_move(c, p, Tables(), "left", 2, "earthquake")
    assert r == {"pos": "left", "battler": 0, "slot": 2, "old_move": None, "old_pp": 0, "move": "Earthquake",
                 "move_id": 89, "pp": 10}
    assert c.read(BMONS + 0xC + 4, 2) == struct.pack("<H", 89) and c.read(BMONS + 0x24 + 2, 1) == bytes([10])
    r = dev.set_battle_move(c, p, Tables(), "left", 0, "57")          # by id
    assert (r["old_move"], r["old_pp"], r["move"], r["pp"]) == ("Tackle", 20, "Surf", 15)
    assert all(BMONS <= a < BMONS + STRIDE for a, _ in c.writes)      # battler 0 only; party untouched


def test_set_battle_move_refuses_with_nothing_written():
    p, t = battle_profile(), Tables()
    for c, args, msg in ((battle_client(in_battle=False), ("left", 0, "Surf"), "not in a battle"),
                         (battle_client(), ("right", 0, "Surf"), "empty"),
                         (battle_client(), ("left", 4, "Surf"), "slot"),
                         (battle_client(), ("middle", 0, "Surf"), "left or right"),
                         (battle_client(), ("left", 0, "Earthqake"), "unknown move.*earthquake"),
                         (battle_client(), ("left", 0, "999"), "unknown move")):
        with pytest.raises(dev.DevError, match=msg):
            dev.set_battle_move(c, p, t, *args)
        assert c.writes == []


def test_set_battle_move_verifies_the_write():
    c, p = battle_client(), battle_profile()
    c.write = lambda a, b: c.writes.append((a, b))          # the write does not stick
    with pytest.raises(dev.DevError, match="verification failed") as e:
        dev.set_battle_move(c, p, Tables(), "left", 1, "Surf")
    assert e.value.data["move"] == "Surf" and e.value.data["old_move"] == "Pound"


def _cmd_set_battle_move(monkeypatch):
    import argparse
    from pipeline import cli
    from pipeline.emu import client as emu
    c = battle_client()
    monkeypatch.setattr(emu, "EmuClient", lambda: c)
    monkeypatch.setattr("pipeline.rom.profile.load_profile", lambda r: battle_profile())
    monkeypatch.setattr(dev, "load_tables", lambda rom_id, prof: Tables())
    ns = argparse.Namespace(rom_id="rom1", dev_cmd="set-battle-move", pos="left", slot=3, move="Earthquake")
    return c, cli.cmd_dev(ns)


def test_set_battle_move_on_a_test_run_is_logged_with_old_and_new_move(session, monkeypatch):
    d = session("pipeline-tests", "active")
    c, code = _cmd_set_battle_move(monkeypatch)
    assert code == 0 and c.read(BMONS + 0xC + 6, 2) == struct.pack("<H", 89)
    ev = json.loads((d / "events.jsonl").read_text().splitlines()[-1])
    assert ev["type"] == "cheat" and ev["data"]["what"] == "set-battle-move"
    assert ev["data"]["old_move"] is None and ev["data"]["move"] == "Earthquake" and ev["data"]["slot"] == 3


def test_set_battle_move_on_a_real_run_writes_nothing(session, monkeypatch):
    d = session("main-story", "active")
    c, code = _cmd_set_battle_move(monkeypatch)
    assert code == 1 and c.writes == [] and not (d / "events.jsonl").exists()


def test_set_battle_move_cli_parses():
    from pipeline import cli
    ns = cli.build_parser().parse_args(["dev", "set-battle-move", "rom1", "right", "1", "Surf"])
    assert (ns.dev_cmd, ns.pos, ns.slot, ns.move) == ("set-battle-move", "right", 1, "Surf")
