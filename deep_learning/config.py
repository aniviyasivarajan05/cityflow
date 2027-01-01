from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from forecasting.config import ForecastPaths

# Raise this when a change of the code alters results.
DEEP_VERSION = "1.0.0"

KINDS = ("gru", "tcn", "transformer")

# Version of the saved model if a network replaces the trees of version 1
NETWORK_MODEL_VERSION = "2.0.0"

# The forecast is the middle one. It minimises the absolute error, like the other models.
QUANTILES = (0.1, 0.5, 0.9)


@dataclass(frozen=True)
class Choice:
    """One of the settings that are compared for every kind of network."""

    width: int
    learning_rate: float

    @property
    def name(self) -> str:
        return f"width-{self.width}-rate-{self.learning_rate:g}"


@dataclass(frozen=True)
class DeepSettings:
    """Everything that changes results. docs/deep-learning.md explains the choices."""

    seeds: tuple[int, ...] = (42, 43, 44)
    threads: int = 8
    choices: tuple[Choice, ...] = (
        Choice(32, 1e-3),
        Choice(32, 3e-3),
        Choice(64, 1e-3),
        Choice(64, 3e-3),
    )
    training_windows: int = 1_000_000
    tuning_windows: int = 200_000
    # Validation windows that decide about settings and the end of training
    check_windows: int = 50_000
    scaling_windows: int = 200_000
    epochs: int = 6
    tuning_epochs: int = 4
    # Training ends after this many epochs in a row without a lower validation error.
    patience: int = 2
    batch: int = 1_024
    chunk: int = 20_000
    weight_decay: float = 1e-4
    longest_gradient: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class DeepPaths:
    """Generated files, next to those of the other models. Git ignores them."""

    run_id: str
    root: Path = ForecastPaths().root / "deep-learning"

    @property
    def run(self) -> Path:
        return self.root / "runs" / self.run_id

    @property
    def report(self) -> Path:
        return self.root / "report"

    @property
    def test_log(self) -> Path:
        return self.root / "test-evaluations.json"


