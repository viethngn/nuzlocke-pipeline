"""Generate pipeline/rom/data/expansion_1_9_3_move_effects.json from the pinned header.

Usage: python scripts/gen_move_effects.py <path to battle_move_effects.h>
The header is include/constants/battle_move_effects.h at tag expansion/1.9.3 of
rh-hideout/pokeemerald-expansion. Enum ids are declaration order from 0, unless
an entry has an explicit `= N`.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

SOURCE = ("https://raw.githubusercontent.com/rh-hideout/pokeemerald-expansion/"
          "expansion/1.9.3/include/constants/battle_move_effects.h")
OUT = Path(__file__).resolve().parent.parent / "pipeline/rom/data/expansion_1_9_3_move_effects.json"


def parse(text: str) -> dict[str, int]:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
    body = re.search(r"enum\s*\{(.*?)\}\s*;", text, re.S).group(1)
    out: dict[str, int] = {}
    nxt = 0
    for item in body.split(","):
        item = item.strip()
        if not item:
            continue
        name, _, val = item.partition("=")
        name = name.strip()
        if val.strip():
            nxt = int(val.strip(), 0)
        if name.startswith("EFFECT_"):
            out[name] = nxt
        nxt += 1
    return out


if __name__ == "__main__":
    effects = parse(Path(sys.argv[1]).read_text())
    OUT.write_text(json.dumps({"source": SOURCE, "effects": effects}, indent=1) + "\n")
    print(f"wrote {len(effects)} effects to {OUT}")
