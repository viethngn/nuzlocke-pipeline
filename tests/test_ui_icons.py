"""Menu icons cropped to their own art (pipeline/ui/icons.py)."""
from pipeline.rom.sprites.gfx import read_png_indexed, write_png
from pipeline.ui.icons import trim_icon

PAL = [(i, i, i) for i in range(16)]


def test_trim_icon_keeps_only_the_art(tmp_path):
    src, dst = tmp_path / "src.png", tmp_path / "dst.png"
    write_png(src, [[0, 0, 0, 0, 0, 0],
                    [0, 0, 1, 0, 0, 0],
                    [0, 2, 0, 3, 0, 0],
                    [0, 0, 0, 0, 0, 0]], PAL)
    assert trim_icon(src, dst) == (3, 2)
    assert read_png_indexed(dst) == ([[0, 1, 0], [2, 0, 3]], PAL)


def test_empty_icon_is_copied_whole(tmp_path):
    src, dst = tmp_path / "src.png", tmp_path / "dst.png"
    write_png(src, [[0] * 4 for _ in range(2)], PAL)
    assert trim_icon(src, dst) == (4, 2)
    assert dst.read_bytes() == src.read_bytes()
