"""Global frame limits, read once per process."""
import json
import sys
from pathlib import Path
from typing import NamedTuple


class Performance(NamedTuple):
    active_fps: int = 30
    paused_fps: int = 10
    preview_fps: int = 15


def load_performance(path: Path) -> Performance:
    try:
        values = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return Performance()
    if not isinstance(values, dict):
        return Performance()

    def fps(key, default):
        value = values.get(key)
        return value if type(value) is int and 1 <= value <= 1000 else default

    return Performance(**{k: fps(k, v) for k, v in Performance()._asdict().items()})


_root = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]
limits = load_performance(_root / "configs" / "performance.json")
