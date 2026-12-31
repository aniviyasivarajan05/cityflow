"""The congestion levels, which all parts of CityFlow read from one file."""

import json
from typing import Any, Literal

from app.core.config import PROJECT_ROOT

LevelKey = Literal["severe", "congested", "slow", "free"]

LEVELS_FILE = PROJECT_ROOT / "shared" / "congestion-levels.json"
# Slowest first. Each level ends where the next one starts.
LEVELS: list[dict[str, Any]] = json.loads(LEVELS_FILE.read_text(encoding="utf-8"))["levels"]
# Below this share of the free-flow speed, traffic is congested or severely congested.
CONGESTED_RATIO: float = next(
    level["from_ratio"] for level in LEVELS if level["key"] == "slow"
)
