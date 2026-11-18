import json

import pytest

from pipeline.paths import rom_dir
from pipeline.rom import sprites
from pipeline.rom.sprites import gfx, items, trainers
from tests.test_sprites_pokemon import full_species, make

SEAGLASS = "seaglass-3.0-b9f4d332"
ROM_FILE = rom_dir(SEAGLASS) / "rom" / "Pokemon Seaglass V3.0.gba"
needs_rom = pytest.mark.skipif(not ROM_FILE.exists(), reason="Seaglass ROM not present")


def _tree(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _fake(monkeypatch, tmp_dir_name="x"):
    def fake_trainers(rom, tables, trs, out_dir):
        out_dir.mkdir(parents=True, exist_ok=True)
        px = [[1] * 64 for _ in range(64)]
        gfx.write_png(out_dir / "5.png", px, [(0, 0, 0)] + [(255, 0, 0)] * 15)
        return {"5": {"file": "5.png", "trainers": [1]}, "_undecoded": [7]}

    def fake_items(rom, tables, out_dir):
        out_dir.mkdir(parents=True, exist_ok=True)
        px = [[2] * 24 for _ in range(24)]
        gfx.write_png(out_dir / "ball.png", px, [(0, 0, 0)] * 2 + [(0, 255, 0)] * 14)
        return {"1": {"slug": "ball", "file": "ball.png"}, "_undecoded": [585, 600, 3]}

    monkeypatch.setattr(trainers, "export_trainers", fake_trainers)
    monkeypatch.setattr(items, "export_items", fake_items)


def test_build_sprites_manifest_and_determinism(tmp_path, monkeypatch):
    from pipeline.rom.extract import items as item_ext
    _fake(monkeypatch)
    monkeypatch.setattr(item_ext, "is_tm", lambda rom, tables, i: i in (585, 600))     # the item data's TM/HM pocket
    rom, tables, _ = make(["", "Foo"], lambda b: full_species(b, 1))
    out = tmp_path / "sprites"
    m = sprites.build_sprites(rom, tables, [{"id": 1}], out)
    assert set(m) == {"pokemon", "trainers", "items", "undecoded", "counts"}
    assert "_undecoded" not in m["trainers"] and "_undecoded" not in m["items"]
    assert m["trainers"]["5"]["file"] == "trainers/5.png"
    assert m["items"]["1"]["file"] == "items/ball.png"
    kinds = {(u["kind"], tuple(u.get("ids", [u.get("pic_id")]))) for u in m["undecoded"]}
    assert ("trainer", (7,)) in kinds and ("item", (585, 600)) in kinds and ("item", (3,)) in kinds
    tm = next(u for u in m["undecoded"] if u.get("range"))
    assert "tinted by move type" in tm["reason"] and tm["range"] == [585, 600]
    assert m["counts"]["pokemon"] == 1 and m["counts"]["sheets"] == {
        "pokemon-front": 1, "icons": 1, "trainers": 1, "items": 1}
    for s in ("pokemon-front", "icons", "trainers", "items"):
        assert (out / "sheets" / f"{s}.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert json.loads((out / "sprites.json").read_text()) == m
    first = _tree(out)
    sprites.build_sprites(rom, tables, [{"id": 1}], out)
    assert _tree(out) == first


@needs_rom
def test_rom_manifest_counts():
    p = rom_dir(SEAGLASS) / "extracted" / "sprites" / "sprites.json"
    if not p.exists():
        pytest.skip("sprites not exported")
    m = json.loads(p.read_text())
    assert m["counts"]["pokemon"] == 502 and m["counts"]["trainers"] == 93
