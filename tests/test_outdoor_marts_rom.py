"""D-346 on Seaglass: Petalburg City's street stall (map 0.0, objects 10 and 11 behind counter tiles) is a mart in
places.json with its badge variants, its clerk is reached across the counter, and with eight badges and flag 2175
clear the open variants sell Choice Band but not Leftovers."""
import json
from types import SimpleNamespace as NS

from pipeline import paths
from pipeline.exec.field import FieldMixin
from pipeline.exec.mart import MartMixin
from pipeline.state.reader import GameState
from tests.test_grid_ball_hint_independent import _Rom
from tests.test_world_graph import SEAGLASS, needs_rom

EXTRACTED = paths.rom_dir(SEAGLASS) / "extracted"
BADGES = range(2151, 2159)


def _places():
    return json.loads((EXTRACTED / "places.json").read_text())["places"]


def test_places_lists_the_petalburg_stall_with_its_variants():
    stall = {p["object"]["local_id"]: p for p in _places() if p["kind"] == "mart" and p["map"] == "0.0"}
    assert {k: (p["object"]["x"], p["object"]["y"], p.get("outdoor")) for k, p in stall.items()} == {
        10: (10, 9, True), 11: (11, 9, True)}
    assert all(p["town"] == "Petalburg City" and p["when"] for p in stall.values())


class _Shop(MartMixin):
    profile = NS(rom_id=SEAGLASS)

    def _nav(self):
        return NS(places=_places())


def _state(*ns):
    fl = bytearray(300)
    for n in ns:
        fl[n // 8] |= 1 << n % 8
    return GameState(frame=0, mode="overworld", map_group=0, map_num=0, x=11, y=11, objects=[], badges=[],
                     flags=bytes(fl))


def test_eight_badges_without_flag_2175_sell_choice_band_but_not_leftovers():
    shop, s = _Shop(), _state(*BADGES)
    assert [o["local_id"] for o in shop._clerks("0.0", 442, s)] == [11]                # Choice Band
    assert shop._clerks("0.0", 472, s) == []                                            # Leftovers
    assert "0.0" in shop._sellers(442, s) and "0.0" not in shop._sellers(472, s)
    assert "0.0" in shop._sellers(472, _state(*BADGES, 2175))
    assert shop._clerks("0.0", 442, _state(*BADGES[:7])) == []                         # seven badges: not yet


@needs_rom
def test_the_stall_clerk_is_reached_across_the_counter():
    world = _Rom()._map_world("0.0")
    s = NS(x=11, y=12, elevation=world.tile(11, 12)[2], objects=[])
    for x in (10, 11):
        assert FieldMixin._nurse_spot(None, world, s, {"x": x, "y": 9}) == ((x, 11), "up")
