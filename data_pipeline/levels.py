"""The congestion levels, which all parts of CityFlow read from one file."""

import json
from pathlib import Path

import numpy as np

# Read by the backend, the website and all Python packages
LEVELS_FILE = Path(__file__).resolve().parents[1] / "shared" / "congestion-levels.json"

_content = json.loads(LEVELS_FILE.read_text(encoding="utf-8"))
# Slowest first
LEVELS: tuple[dict, ...] = tuple(_content["levels"])
LEVEL_KEYS: tuple[str, ...] = tuple(level["key"] for level in LEVELS)
LEVEL_LIMITS: tuple[float, ...] = tuple(level["from_ratio"] for level in LEVELS[1:])
SEVERE, CONGESTED, SLOW, FREE = range(4)
# Traffic is congested, or severely congested, below the start of the level "slow".
CONGESTED_RATIO: float = LEVELS[SLOW]["from_ratio"]


def get_levels(speed: np.ndarray, free_flow: np.ndarray | float) -> np.ndarray:
    """Number the level of each speed, from 0 for severe to 3 for free. Missing gives -1.

    Speeds are compared with a share of the free-flow speed, like everywhere else, so that a
    speed exactly at a limit belongs to the faster level.
    """
    speed = np.asarray(speed)
    levels = np.zeros(np.broadcast_shapes(speed.shape, np.shape(free_flow)), dtype=np.int8)
    for limit in LEVEL_LIMITS:
        levels += speed >= limit * free_flow
    return np.where(np.isfinite(speed) & np.isfinite(free_flow), levels, -1).astype(np.int8)
