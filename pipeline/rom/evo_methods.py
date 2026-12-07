"""Expansion 1.9.3 `EVO_*` ids -> method names, from the vendored table battle_preview also reads; vanilla pokeemerald's
from data/pokeemerald_evolution_methods.json (`method_name(m, "vanilla")`)."""
import json
from pathlib import Path

from pipeline.rom.engine import load_engine_data

_JSON = Path(__file__).resolve().parent / "data" / "expansion_1_9_3_evolution_methods.json"
_IDS = json.loads(_JSON.read_text())["methods"]
EVO_METHODS = {v: k.removeprefix("EVO_") for k, v in _IDS.items()}
EVO_LEVEL = _IDS["EVO_LEVEL"]
EVO_LEVEL_SHEDINJA =_IDS["EVO_LEVEL_SHEDINJA"]
EVO_NONE = _IDS["EVO_NONE"]          # a breeding/form marker in the evolutions array, not an evolution


_VANILLA = {v: k.removeprefix("EVO_") for k, v in load_engine_data("evolution_methods", "vanilla")["methods"].items()}


def method_name(method: int, layout: str | None = None) -> str:
    return (_VANILLA if layout == "vanilla" else EVO_METHODS).get(method, f"UNKNOWN_{method}")
