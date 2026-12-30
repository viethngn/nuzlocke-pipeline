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
GMAIN, BMONS, STRIDE, BATTLE_CB, OW_CB = 0x03002000, 0x02024084, 0x60, 0x08038001, 0x08085001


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
        self.put(GMAIN + 4, struct.pack("<I", OW_CB))                 # on the overworld: not in a battle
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
         "gPlayerPartyCount": Symbol(COUNT, 1, ["t"]), "gMain": Symbol(GMAIN, 8, ["t"])}
    pk = {n: {"index": i, "offset": off, "slots": 4} for i, (n, off) in enumerate(POCKETS.items())}
    return Profile(rom_id="t", sha1="", base="x", layout="expansion", symbols=s,
                   mode_signatures={"battle": BATTLE_CB, "overworld": OW_CB}, layouts={"Bag": {"pockets": pk}})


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


def test_heal_party_never_raises_the_dead_by_the_rules(session):
    """Fix wave round 5, item 11 (live fault 8): heal-party gave HP to a member dead by the rules."""
    d = session("pipeline-tests", "active")
    (d / "events.jsonl").write_text(json.dumps({"id": "e000001", "type": "death", "data": {"personality": 0xBEEF,
                                                                                         "species": 10}}) + "\n")
    c, p = Client(), profile()
    c.put(PARTY + 100, struct.pack("<I", 0xBEEF))                 # slot 2 is the dead one
    c.put(PARTY + 100 + 0x56, struct.pack("<H", 0))
    assert dev.heal_party(c, p, dev.dead_personalities(dev.require_test_run("rom1"))) == \
        {"healed": 1, "skipped_dead_slots": [2]}
    assert struct.unpack("<H", c.read(PARTY + 100 + 0x56, 2))[0] == 0 and struct.unpack("<H", c.read(PARTY + 0x56, 2))[0] == 20


@pytest.fixture
def session(tmp_path, monkeypatch, real_active_run):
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


def test_a_process_that_switched_runs_acts_on_the_new_run(session):
    """The run is read when the cheat runs: a long-lived process sees the session written after its first call."""
    d1 = session("pipeline-tests", "active", run_id="t1")
    assert dev.require_test_run("rom1").dir == d1
    d2 = session("pipeline-tests", "active", run_id="t2")
    assert dev.require_test_run("rom1").dir == d2
    session("main-story", "active", run_id="real")
    with pytest.raises(dev.DevError, match="real runs never cheat"):
        dev.require_test_run("rom1")


def test_require_test_run_asks_context_each_call(session, monkeypatch):
    """No name bound at import: whatever pipeline.run.context.active_run is now decides (a test's stand-in too)."""
    from pipeline.run import context
    from pipeline.run.context import RunRef
    session("main-story", "active", run_id="real")
    d = session("pipeline-tests", "active", run_id="t1")
    session("main-story", "active", run_id="real")
    monkeypatch.setattr(context, "active_run", lambda: RunRef("rom1", "t1", d))
    assert dev.require_test_run("rom1").dir == d
    monkeypatch.setattr(context, "active_run", lambda: RunRef("rom1", "real", d.parent / "real"))
    with pytest.raises(dev.DevError, match="real runs never cheat"):
        dev.require_test_run("rom1")


def test_no_session_refuses(tmp_path, monkeypatch, real_active_run):
    monkeypatch.setattr(launch, "SESSION", tmp_path / "none.json")
    with pytest.raises(dev.DevError, match="no active run"):
        dev.require_test_run("rom1")


def test_a_cheat_is_logged_as_a_user_event(session):
    d = session("pipeline-tests", "active")
    run = dev.require_test_run("rom1")
    eid = dev.log_cheat(run, "give-item", {"item": "Potion", "qty": 5})
    ev = json.loads((d / "events.jsonl").read_text().splitlines()[-1])
    assert ev["id"] == eid and ev["type"] == "cheat" and ev["source"] == "user" and ev["data"]["item"] == "Potion"


def test_cheats_are_mcp_tools_only_as_dev_tools():
    """D-505: the cheats are MCP tools named dev_* (gated like `nuz dev`), never under a play tool's name."""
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


# --- battle fixtures: gBattleMons, the game in a battle or on the overworld ---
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


def test_every_cheat_refuses_in_a_battle_with_nothing_written():
    """D-182: no cheat may change a battle; the refusal comes before any write."""
    calls = {"give-item": lambda c, p: dev.give_item(c, p, ITEMS, "Potion", 1),
             "set-money": lambda c, p: dev.set_money(c, p, 5),
             "heal-party": lambda c, p: dev.heal_party(c, p),
             "set-party-mon": lambda c, p: dev.set_party_mon(c, p, PartyTables(), 0, hp=1),
             "set-flag": lambda c, p: dev.set_flag(c, p, 1001, True),
             "set-badges": lambda c, p: dev.set_badges(c, p, 1)}
    for name, call in calls.items():
        c, p = (party_client(in_battle=True), party_profile()) if name == "set-party-mon" else (battle_client(), flags_profile())
        with pytest.raises(dev.DevError, match="outside a battle"):
            call(c, p)
        assert c.writes == [], name
    c = WarpClient()
    c.put(GMAIN + 4, struct.pack("<I", BATTLE_CB))
    c.writes = []
    with pytest.raises(dev.DevError, match="outside a battle"):
        dev.warp(c, warp_profile(), 1, 3, 1, 1)
    assert c.writes == []


def test_a_profile_without_a_battle_signature_refuses_every_cheat():
    p = profile()
    del p.mode_signatures["battle"]
    c = Client()
    for call in (lambda: dev.give_item(c, p, ITEMS, "Potion", 1), lambda: dev.set_money(c, p, 5),
                 lambda: dev.heal_party(c, p)):
        with pytest.raises(dev.DevError, match="cannot tell whether a battle is on"):
            call()
    assert c.writes == []


def test_set_battle_move_is_gone():
    from pipeline import cli
    assert not hasattr(dev, "set_battle_move")
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["dev", "set-battle-move", "rom1", "right", "1", "Surf"])


# --- set-party-mon: encrypted substructs, checksum and stats rewritten; decoded back by the state reader ---
from tests.helpers.mon_builder import build_party_mon  # noqa: E402

SPECIES = {"280": {"growth_rate": "slow", "base": {"hp": 28, "atk": 25, "def": 25, "spe": 40, "spa": 45, "spd": 35}}}


class PartyTables(Tables):
    ITEMS = {0: "", 13: "Potion", 200: "Leftovers"}

    def item_id(self, name):
        return next((i for i, n in self.ITEMS.items() if n and n.lower() == name.lower()), None)

    def item(self, i):
        from types import SimpleNamespace
        return SimpleNamespace(id=i, name=self.ITEMS.get(i, ""))

    def species(self, i):
        from types import SimpleNamespace
        return SimpleNamespace(id=i, name={280: "Ralts"}[i])


def party_client(layout="expansion", in_battle=False):
    c = battle_client(in_battle)
    c.put(PARTY, build_party_mon(layout=layout, personality=0x0BADF00D, nickname="LONGNAMEXYZW", species=280,
                                 exp=125, level=5, hp=12, max_hp=20, moves=(33, 1, 0, 0), pp=(35, 35, 0, 0)))
    c.writes = []
    return c


def party_profile(layout="expansion"):
    p = battle_profile()
    p.layout = layout
    return p


@pytest.mark.parametrize("layout", ["expansion", "vanilla"])
def test_set_party_mon_rewrites_level_stats_and_checksum_the_reader_accepts(layout):
    from pipeline.state.pokemon import decode_party_mon
    from pipeline.state.storage import calc_stats, exp_for_level
    c, p = party_client(layout), party_profile(layout)
    old = decode_party_mon(c.read(PARTY, 100), layout)
    r = dev.set_party_mon(c, p, PartyTables(), 0, level=20, moves=["Earthquake", "surf"], held_item="Leftovers",
                          status="par", species=SPECIES)
    m = decode_party_mon(c.read(PARTY, 100), layout)
    want = calc_stats(SPECIES["280"]["base"], old.ivs, old.evs, 20, old.nature)
    assert (m.level, m.exp, m.max_hp, m.hp) == (20, exp_for_level(20, "slow"), want["hp"], want["hp"] - 8)
    assert m.stats == {k: want[k] for k in ("atk", "def", "spe", "spa", "spd")}
    assert (m.moves, m.pp, m.held_item, m.status) == ([89, 57, 0, 0], [10, 15, 0, 0], 200, 1 << 6)
    assert (m.nickname, m.ivs, m.personality) == (old.nickname, old.ivs, old.personality)   # the rest is untouched
    assert r["before"]["level"] == 5 and r["after"] == {"level": 20, "exp": m.exp, "hp": m.hp, "max_hp": m.max_hp,
                                                        "status": "par", "moves": ["Earthquake", "Surf"],
                                                        "held_item": "Leftovers", "friendship": old.friendship}
    assert all(PARTY <= a < PARTY + 100 for a, _ in c.writes)


@pytest.mark.parametrize("layout", ["expansion", "vanilla"])
def test_set_party_mon_friendship_writes_the_byte_decode_reads(layout):
    from dataclasses import replace
    from pipeline.state.pokemon import decode_party_mon
    c, p = party_client(layout), party_profile(layout)
    old = decode_party_mon(c.read(PARTY, 100), layout)
    r = dev.set_party_mon(c, p, PartyTables(), 0, friendship=1)
    m = decode_party_mon(c.read(PARTY, 100), layout)                    # a Mon: the checksum holds
    assert m.friendship == 1 and r["after"]["friendship"] == 1 and old.friendship != 1
    assert replace(m, friendship=old.friendship) == old                 # nothing else changed
    with pytest.raises(dev.DevError, match="friendship is 0..255"):
        dev.set_party_mon(party_client(layout), p, PartyTables(), 0, friendship=256)


def test_set_party_mon_exp_to_next_and_hp():
    from pipeline.state.pokemon import decode_party_mon
    from pipeline.state.storage import exp_for_level
    c, p = party_client(), party_profile()
    dev.set_party_mon(c, p, PartyTables(), 0, exp_to_next=3, hp=1, species=SPECIES)
    m = decode_party_mon(c.read(PARTY, 100), "expansion")
    assert m.level == 5 and m.exp == exp_for_level(6, "slow") - 3 and m.hp == 1


def test_set_party_mon_refuses_with_nothing_written():
    t = PartyTables()
    for c, kw, msg in ((party_client(in_battle=True), {"hp": 1}, "outside a battle"),
                       (party_client(), {"slot": 3, "hp": 1}, "party slot"),
                       (party_client(), {"level": 10, "exp": 5}, "not a level 10 amount"),
                       (party_client(), {"level": 10}, "growth_rate"),        # no species record
                       (party_client(), {"hp": 99}, "hp is 0..20"),
                       (party_client(), {"status": "sleepy"}, "status"),
                       (party_client(), {"moves": ["Earthqake"]}, "unknown move")):
        kw = {"slot": 0, **kw}
        with pytest.raises(dev.DevError, match=msg):
            dev.set_party_mon(c, party_profile(), t, kw.pop("slot"), **kw,
                              species=SPECIES if "growth_rate" not in msg else {})
        assert c.writes == []


# --- set-flag / set-badges: SaveBlock1 flags bits ---
FLAGS_OFF = 0x1270


def flags_profile():
    p = profile()
    p.symbols["sb1.flags"] = Symbol(FLAGS_OFF, 300, ["t"])
    p.mechanics = {"badge_flags": [2151, 2152, 2153]}
    return p


def test_set_flag_sets_and_clears_one_bit():
    c, p = Client(), flags_profile()
    c.put(SB1 + FLAGS_OFF + 125, bytes([0b1000_0001]))
    assert dev.set_flag(c, p, 1001, True) == {"flag": 1001, "before": False, "after": True}
    assert c.read(SB1 + FLAGS_OFF + 125, 1) == bytes([0b1000_0011])
    assert dev.set_flag(c, p, 1000, False)["after"] is False and c.read(SB1 + FLAGS_OFF + 125, 1) == bytes([0b1000_0010])
    with pytest.raises(dev.DevError, match="outside"):
        dev.set_flag(c, p, 2400, True)


def test_set_badges_owns_the_first_n_only():
    c, p = Client(), flags_profile()
    c.put(SB1 + FLAGS_OFF + 2153 // 8, bytes([1 << 2153 % 8]))      # badge 3 owned, 1 and 2 not
    assert dev.set_badges(c, p, 2) == {"before": [3], "after": [1, 2]}
    with pytest.raises(dev.DevError, match="0..3"):
        dev.set_badges(c, p, 4)
    del p.mechanics["badge_flags"]
    with pytest.raises(dev.DevError, match="badge flags"):
        dev.set_badges(c, p, 1)


# --- warp: SaveBlock1 location/pos, then gMain callback1/2 = NULL/CB2_LoadMap; the game loads the map ---
LOC_OFF, POS_OFF, LOAD_MAP, LOCK = 0x4, 0x0, 0x08086001, 0x03000F00


class WarpClient(Client):
    """advance() plays the game: a CB2_LoadMap frame moves SaveBlock1 (as a map load does) and returns to overworld."""

    def __init__(self, loads=True):
        super().__init__()
        self.loads = loads
        self.put(GMAIN, struct.pack("<II", 0x08085555, OW_CB))
        self.put(SB1 + POS_OFF, struct.pack("<hh", 7, 8))
        self.put(SB1 + LOC_OFF, struct.pack("<bbbxhh", 0, 9, 1, -1, -1))
        self.writes = []

    def advance(self, n):
        if self.loads and struct.unpack("<I", self.read(GMAIN + 4, 4))[0] == LOAD_MAP:
            moved = SB1 + 0x40
            self.put(moved, self.read(SB1, 12))
            self.put(PTR1, struct.pack("<I", moved))
            self.put(GMAIN, struct.pack("<II", 0x08085555, OW_CB))


def warp_profile():
    p = battle_profile()
    p.symbols.update({"sb1.location": Symbol(LOC_OFF, 8, ["t"]), "sb1.pos": Symbol(POS_OFF, 4, ["t"]),
                      "sLockFieldControls": Symbol(LOCK, 1, ["t"])})
    p.mode_signatures["load_map"] = LOAD_MAP
    p.rom_tables = {"map_groups": {"groups": [57, 5]}}
    return p


def test_warp_writes_location_pos_then_starts_the_games_map_load():
    c, p = WarpClient(), warp_profile()
    r = dev.warp(c, p, 1, 3, 10, 12, (20, 20))
    assert r == {"before": {"map": [0, 9], "pos": [7, 8]}, "after": {"map": [1, 3], "pos": [10, 12]},
                 "settled": True, "settle_frames": 4}
    assert c.writes[0] == (SB1 + LOC_OFF, struct.pack("<bbbxhh", 1, 3, -1, 10, 12))
    assert c.writes[1] == (SB1 + POS_OFF, struct.pack("<hh", 10, 12))
    assert c.writes[2] == (GMAIN, struct.pack("<II", 0, LOAD_MAP)) and len(c.writes) == 3


class SlowWarpClient(WarpClient):
    """callback2 reads CB2_LoadMap for ``load_reads`` reads, then overworld with the lock held for ``lock_reads``."""

    def __init__(self, load_reads, lock_reads):
        super().__init__()
        self.load_reads, self.lock_reads, self.advanced, self.keys = load_reads, lock_reads, 0, []

    def press(self, *a, **k):
        self.keys.append(a)

    def advance(self, n):
        self.advanced += n
        if struct.unpack("<I", self.read(GMAIN + 4, 4))[0] != LOAD_MAP:
            self.lock_reads -= 1
            if self.lock_reads <= 0:
                self.put(LOCK, b"\x00")
            return
        self.load_reads -= 1
        if self.load_reads <= 0:
            super().advance(n)
            self.put(LOCK, b"\x01")             # the field script still holds the controls after the load


def test_warp_waits_for_the_map_load_and_the_field_to_settle():
    c, p = SlowWarpClient(load_reads=12, lock_reads=5), warp_profile()
    r = dev.warp(c, p, 1, 3, 10, 12, (20, 20))
    assert r["settled"] is True and r["settle_frames"] == c.advanced == 4 * (12 + 5)
    assert r["after"] == {"map": [1, 3], "pos": [10, 12]} and c.keys == [] and len(c.writes) == 3


def test_warp_that_never_settles_says_so_after_240_frames():
    c, p = SlowWarpClient(load_reads=12, lock_reads=10**6), warp_profile()
    r = dev.warp(c, p, 1, 3, 10, 12, (20, 20))
    assert r["settled"] is False and "settle_frames" not in r and c.advanced == dev.WARP_SETTLE_FRAMES == 240
    assert "did not finish in 240 frames" in r["warning"] and "dialogue" in r["warning"] and c.keys == []
    assert r["after"] == {"map": [1, 3], "pos": [10, 12]}


def test_warp_refuses_with_nothing_written():
    def locked():
        c = WarpClient()
        c.put(LOCK, b"\x01")
        c.writes = []
        return c

    def in_battle():
        c = WarpClient()
        c.put(GMAIN + 4, struct.pack("<I", BATTLE_CB))
        c.writes = []
        return c
    for c, p, args, msg in ((WarpClient(), warp_profile(), (2, 0, 1, 1, None), "no map 2.0"),
                            (WarpClient(), warp_profile(), (1, 5, 1, 1, None), "no map 1.5"),
                            (WarpClient(), warp_profile(), (1, 3, 20, 1, (20, 20)), "off map"),
                            (locked(), warp_profile(), (1, 3, 1, 1, None), "locked"),
                            (in_battle(), warp_profile(), (1, 3, 1, 1, None), "outside a battle")):
        with pytest.raises(dev.DevError, match=msg):
            dev.warp(c, p, *args)
        assert c.writes == []
    p = warp_profile()
    del p.mode_signatures["load_map"]
    with pytest.raises(dev.DevError, match="load_map"):
        dev.warp(WarpClient(), p, 1, 3, 1, 1)


def test_warp_that_never_loads_is_an_error_with_the_writes_on_record():
    c, p = WarpClient(loads=False), warp_profile()
    with pytest.raises(dev.DevError, match="did not return") as e:
        dev.warp(c, p, 1, 3, 1, 1)
    assert e.value.data["before"]["map"] == [0, 9]


# --- the new subcommands through `nuz dev`: refused on a real run, one cheat event on a test run ---
NEW_CMDS = (
    ("set-party-mon", ["0", "--hp", "3"], lambda: party_client(), party_profile),
    ("set-flag", ["0x3E9", "on"], Client, flags_profile),
    ("set-badges", ["2"], Client, flags_profile),
    ("warp", ["1", "3", "10", "12"], WarpClient, warp_profile),
)


def _cmd(monkeypatch, name, argv, make_client, make_profile):
    from pipeline import cli
    from pipeline.emu import client as emu
    c = make_client()
    monkeypatch.setattr(emu, "EmuClient", lambda: c)
    monkeypatch.setattr("pipeline.rom.profile.load_profile", lambda r: make_profile())
    monkeypatch.setattr(dev, "load_tables", lambda rom_id, prof: PartyTables())
    monkeypatch.setattr(dev, "load_species", lambda rom_id: SPECIES)
    monkeypatch.setattr(dev, "map_size", lambda rom_id, prof, g, n: (20, 20))
    return c, cli.cmd_dev(cli.build_parser().parse_args(["dev", name, "rom1", *argv]))


@pytest.mark.parametrize("name,argv,make_client,make_profile", NEW_CMDS)
def test_new_cheats_log_one_event_on_a_test_run(session, monkeypatch, name, argv, make_client, make_profile):
    d = session("pipeline-tests", "active")
    c, code = _cmd(monkeypatch, name, argv, make_client, make_profile)
    assert code == 0 and c.writes
    cheats = [json.loads(x) for x in (d / "events.jsonl").read_text().splitlines()]
    assert [e["data"]["what"] for e in cheats if e["type"] == "cheat"] == [name]
    assert "before" in cheats[-1]["data"] and "after" in cheats[-1]["data"]


@pytest.mark.parametrize("name,argv,make_client,make_profile", NEW_CMDS)
def test_new_cheats_refuse_on_a_real_run(session, monkeypatch, name, argv, make_client, make_profile):
    d = session("main-story", "active")
    c, code = _cmd(monkeypatch, name, argv, make_client, make_profile)
    assert code == 1 and c.writes == [] and not (d / "events.jsonl").exists()


# --- add-party-mon: a copy of a member in the first empty slot, new personality, checksum the reader accepts ---
def one_member_client(layout="expansion", in_battle=False):
    c = party_client(layout, in_battle)
    c.put(COUNT, bytes([1]))
    c.writes = []
    return c


@pytest.mark.parametrize("layout", ["expansion", "vanilla"])
def test_add_party_mon_copies_a_member_into_the_next_slot(layout):
    from pipeline.state.pokemon import decode_party_mon
    c, p = one_member_client(layout), party_profile(layout)
    old = decode_party_mon(c.read(PARTY, 100), layout)
    r = dev.add_party_mon(c, p, PartyTables(), 0)
    m = decode_party_mon(c.read(PARTY + 100, 100), layout)
    assert c.read(COUNT, 1) == bytes([2]) and r["slot"] == 1 and r["copy_of"] == 0
    assert (m.species, m.level, m.moves, m.ot_id, m.ivs, m.nature) == (old.species, old.level, old.moves, old.ot_id,
                                                                        old.ivs, old.nature)
    assert m.personality == r["personality"] != old.personality and m.nickname == "Ralts"
    assert r["after"]["level"] == 5 and "gift" in r["note"]
    assert decode_party_mon(c.read(PARTY, 100), layout) == old                # the source is untouched


def test_add_party_mon_takes_a_given_personality_but_never_one_in_the_party():
    c, p = one_member_client(), party_profile()
    assert dev.add_party_mon(c, p, PartyTables(), 0, personality=0x1234_5683)["personality"] == 0x1234_5683   # nature 7
    c = one_member_client()
    with pytest.raises(dev.DevError, match="personality"):
        dev.add_party_mon(c, p, PartyTables(), 0, personality=0x0BADF00D)
    assert c.writes == []


def test_add_party_mon_refuses_with_nothing_written():
    def full():
        c = one_member_client()
        c.put(COUNT, bytes([6]))
        c.writes = []
        return c
    for c, slot, msg in ((full(), 0, "full"), (one_member_client(), 1, "party slot"),
                         (one_member_client(in_battle=True), 0, "outside a battle")):
        with pytest.raises(dev.DevError, match=msg):
            dev.add_party_mon(c, party_profile(), PartyTables(), slot)
        assert c.writes == []
    p = party_profile()
    del p.symbols["gPlayerPartyCount"]
    with pytest.raises(dev.DevError, match="not discovered"):
        dev.add_party_mon(one_member_client(), p, PartyTables(), 0)


def test_add_party_mon_through_nuz_dev_only_on_a_test_run(session, monkeypatch):
    d = session("main-story", "active")
    c, code = _cmd(monkeypatch, "add-party-mon", ["0"], one_member_client, party_profile)
    assert code == 1 and c.writes == [] and not (d / "events.jsonl").exists()
    d = session("pipeline-tests", "active")
    c, code = _cmd(monkeypatch, "add-party-mon", ["0"], one_member_client, party_profile)
    assert code == 0 and c.read(COUNT, 1) == bytes([2])
    ev = json.loads((d / "events.jsonl").read_text().splitlines()[-1])
    assert ev["type"] == "cheat" and ev["data"]["what"] == "add-party-mon" and ev["data"]["slot"] == 1


def test_add_party_mon_refuses_another_nature_and_a_source_holding_mail():
    c, p = one_member_client(), party_profile()                     # the source 0x0BADF00D: nature 7
    with pytest.raises(dev.DevError, match="nature"):
        dev.add_party_mon(c, p, PartyTables(), 0, personality=0x1234_5678)   # nature 21
    assert c.writes == []

    class MailTables(PartyTables):
        ITEMS = {**PartyTables.ITEMS, 121: "Orange Mail"}
    c = battle_client(False)
    c.put(PARTY, build_party_mon(layout="expansion", personality=0x0BADF00D, nickname="RALTS", species=280, exp=125, level=5, hp=12,
                                 max_hp=20, moves=(33, 1, 0, 0), pp=(35, 35, 0, 0), held_item=121))
    c.put(COUNT, bytes([1]))
    c.writes = []
    with pytest.raises(dev.DevError, match="Mail"):
        dev.add_party_mon(c, p, MailTables(), 0)
    assert c.writes == []


def test_a_refusal_exits_the_cli_non_zero():
    """task-24 live, fault 23 ("refusals exit with code 0"): the installed `nuz` script is sys.exit(main())."""
    import subprocess
    import sys
    r = subprocess.run([sys.executable, "-m", "pipeline.cli", "dev", "give-item", "no-such-rom", "Potion", "1"],
                       capture_output=True, text=True)
    assert r.returncode == 1 and r.stdout.startswith("refused:")


# --- remove-item: the mirror of give-item; an emptied slot is the game's empty form (id 0, qty 0 under the key) ---
GOGGLES = {**ITEMS, "300": {"id": 300, "name": "Go-Goggles", "pocket": "Key Items"}}


def test_remove_item_empties_the_slot_or_lowers_the_stack():
    c, p = Client(), profile()
    dev.give_item(c, p, GOGGLES, "Go-Goggles", 1)
    r = dev.remove_item(c, p, GOGGLES, "go-goggles")
    assert r == {"item": "Go-Goggles", "item_id": 300, "pocket": "Key Items", "slots": [0], "removed": 1, "qty": 0}
    assert c.read(SB1 + 0x90, 4) == struct.pack("<HH", 0, KEY & 0xFFFF)       # as Client() lays out an empty slot
    dev.give_item(c, p, GOGGLES, "Potion", 5)
    r = dev.remove_item(c, p, GOGGLES, "Potion", 2)
    assert r["removed"] == 2 and r["qty"] == 3
    assert c.read(SB1 + 0x10, 4) == struct.pack("<HH", 13, 3 ^ (KEY & 0xFFFF))
    assert dev.give_item(c, p, GOGGLES, "Go-Goggles", 1)["slot"] == 0          # give-item reads the emptied slot back as free


def test_remove_item_counts_every_slot_of_the_item():
    """The game can hold one item in two slots (a full stack and a second one): the total decides, the last goes first."""
    k = KEY & 0xFFFF
    for qty, slots, left, mem in ((1, [1], 1008, (999, 9)), (None, [1, 0], 0, (0, 0)), (1005, [1, 0], 4, (4, 0))):
        c, p = Client(), profile()
        c.put(SB1 + 0x10, struct.pack("<HHHH", 13, 999 ^ k, 13, 10 ^ k))
        r = dev.remove_item(c, p, GOGGLES, "Potion", qty)
        assert (r["slots"], r["qty"], r["removed"]) == (slots, left, (qty or 1009)), qty
        assert [struct.unpack("<HH", c.read(SB1 + 0x10 + 4 * i, 4))[1] ^ k for i in (0, 1)] == list(mem), qty
    c.put(SB1 + 0x10, struct.pack("<HHHH", 13, 999 ^ k, 13, 10 ^ k))
    c.writes = []
    with pytest.raises(dev.DevError, match="holds 1009 Potion, not 1010"):
        dev.remove_item(c, p, GOGGLES, "Potion", 1010)
    assert c.writes == []


def test_remove_item_refuses_with_nothing_written():
    c, p = Client(), profile()
    dev.give_item(c, p, GOGGLES, "Potion", 5)
    c.writes = []
    for name, qty, msg in (("Potiin", None, "unknown item"), ("Go-Goggles", None, "not in the bag"),
                           ("Potion", 6, "holds 5"), ("Potion", 0, "quantity")):
        with pytest.raises(dev.DevError, match=msg):
            dev.remove_item(c, p, GOGGLES, name, qty)
    c.put(GMAIN + 4, struct.pack("<I", BATTLE_CB))
    with pytest.raises(dev.DevError, match="outside a battle"):
        dev.remove_item(c, p, GOGGLES, "Potion", 1)
    assert c.writes == []


def _remove_cmd(monkeypatch, argv):
    from pipeline import cli
    from pipeline.emu import client as emu
    c, p = Client(), profile()
    dev.give_item(c, p, GOGGLES, "Potion", 5)
    c.writes = []
    monkeypatch.setattr(emu, "EmuClient", lambda: c)
    monkeypatch.setattr("pipeline.rom.profile.load_profile", lambda r: p)
    monkeypatch.setattr(dev, "load_items", lambda rom_id: GOGGLES)
    return c, cli.cmd_dev(cli.build_parser().parse_args(["dev", "remove-item", "rom1", *argv]))


def test_remove_item_through_nuz_dev_logs_a_cheat_only_on_a_test_run(session, monkeypatch):
    d = session("main-story", "active")
    c, code = _remove_cmd(monkeypatch, ["Potion"])
    assert code == 1 and c.writes == [] and not (d / "events.jsonl").exists()
    d = session("pipeline-tests", "active", run_id="r2")
    c, code = _remove_cmd(monkeypatch, ["Potion", "--qty", "2"])
    assert code == 0 and c.writes
    data = json.loads((d / "events.jsonl").read_text().splitlines()[-1])["data"]
    assert data["what"] == "remove-item" and data["removed"] == 2 and data["qty"] == 3
    c, code = _remove_cmd(monkeypatch, ["Go-Goggles"])
    assert code == 1 and c.writes == []


def test_a_remove_item_refusal_exits_the_cli_non_zero():
    import subprocess
    import sys
    r = subprocess.run([sys.executable, "-m", "pipeline.cli", "dev", "remove-item", "no-such-rom", "Potion"],
                       capture_output=True, text=True)
    assert r.returncode == 1 and r.stdout.startswith("refused:")


# --- set-var: one u16 of the SaveBlock1 vars array (0x4000 up), test runs only ---
VARS_OFF = 0x14EC


def vars_profile():
    p = profile()
    p.symbols["sb1.vars"] = Symbol(VARS_OFF, 512, ["t"])
    return p


def test_set_var_writes_the_u16_and_verifies():
    c, p = Client(), vars_profile()
    assert dev.set_var(c, p, 0x4085, 6) == {"var": 0x4085, "old": 0, "new": 6}
    assert c.read(SB1 + VARS_OFF + 2 * 0x85, 2) == struct.pack("<H", 6)
    assert dev.set_var(c, p, 0x40FF, 0xFFFF)["new"] == 0xFFFF


def test_set_var_refuses_with_nothing_written():
    c, p = Client(), vars_profile()
    for var, value, why in ((0x8004, 1, "outside the saved"), (0x3FFF, 1, "outside the saved"),
                            (0x4100, 1, "outside the saved"), (0x4085, 0x10000, "0..65535"), (0x4085, -1, "0..65535")):
        with pytest.raises(dev.DevError, match=why):
            dev.set_var(c, p, var, value)
    with pytest.raises(dev.DevError, match="no sb1.vars"):
        dev.set_var(c, profile(), 0x4085, 6)
    b = battle_client()
    with pytest.raises(dev.DevError, match="outside a battle"):
        dev.set_var(b, vars_profile(), 0x4085, 6)
    assert c.writes == [] and b.writes == []


def test_set_var_through_nuz_dev_logs_on_a_test_run_and_refuses_a_real_run(session, monkeypatch):
    d = session("main-story", "active")
    c, code = _cmd(monkeypatch, "set-var", ["0x4085", "6"], Client, vars_profile)
    assert code == 1 and c.writes == [] and not (d / "events.jsonl").exists()
    d = session("pipeline-tests", "active", run_id="r2")
    c, code = _cmd(monkeypatch, "set-var", ["0x4085", "0x6"], Client, vars_profile)
    assert code == 0 and c.read(SB1 + VARS_OFF + 2 * 0x85, 2) == struct.pack("<H", 6)
    ev = json.loads((d / "events.jsonl").read_text().splitlines()[-1])
    assert ev["type"] == "cheat" and ev["data"] == {"what": "set-var", "var": 0x4085, "old": 0, "new": 6}


def test_of_two_items_with_one_name_dev_takes_the_lowest_id():
    items = {**ITEMS, "999": {**ITEMS["13"], "id": 999}}
    assert dev._item(items, "potion")["id"] == 13
