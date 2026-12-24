"""Menu icons cropped to their own art, so the page can scale each one to fill its box."""
import shutil
from pathlib import Path

from pipeline.rom.sprites.gfx import read_png_indexed, write_png


def trim_icon(src: Path, dst: Path) -> tuple[int, int]:
    """Write `src` cropped to its non-transparent box; returns (width, height). An empty icon is copied whole."""
    rows, pal = read_png_indexed(src)
    ys = [y for y, row in enumerate(rows) if any(row)]
    if not ys:
        shutil.copyfile(src, dst)
        return len(rows[0]), len(rows)
    xs = [x for x, col in enumerate(zip(*rows)) if any(col)]
    out = [row[xs[0]:xs[-1] + 1] for row in rows[ys[0]:ys[-1] + 1]]
    write_png(dst, out, pal)
    return len(out[0]), len(out)
