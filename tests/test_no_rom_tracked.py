"""Legal guard: ROMs, patches, saves and save states must never be tracked by git (D-090)."""
import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
FORBIDDEN = re.compile(r"\.(gba|gb|gbc|nds|ips|ups|bps|xdelta|ppf|zip|7z|rar|sav|srm|sa1|sgm|ss\d+|state)$"
                       r"|(^|/)saves/|^roms/[^/]+/rom/", re.I)


def test_no_rom_or_save_files_tracked():
    out = subprocess.run(["git", "-C", str(REPO), "ls-files"], capture_output=True, text=True, check=True)
    bad = [p for p in out.stdout.splitlines() if FORBIDDEN.search(p)]
    assert not bad, f"ROM/patch/save files are tracked and must be removed from git: {bad}"
