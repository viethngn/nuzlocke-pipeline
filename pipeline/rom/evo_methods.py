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


def method_names(profile) -> dict[int, str]:
    """EVO_* id -> name from the profile's engine data (1.15.2 on, with its patch)."""
    return {v: k.removeprefix("EVO_") for k, v in load_engine_data("evolution_methods", profile)["methods"].items()}


def method_name(method: int, layout: str | dict | None = None) -> str:
    """`layout` "vanilla", None (1.9.3) or a `method_names` map."""
    names = layout if isinstance(layout, dict) else _VANILLA if layout == "vanilla" else EVO_METHODS
    return names.get(method, f"UNKNOWN_{method}")
