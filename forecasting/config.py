from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from data_pipeline.config import PROJECT_ROOT
from data_pipeline.dataset import INTERVAL_MINUTES, READINGS_PER_DAY, READINGS_PER_HOUR

MODEL_NAME = "speed-forecast"
MODEL_VERSION = "1.0.0"

HORIZONS_MINUTES = (15, 30, 60, 120)
HORIZONS = tuple(minutes // INTERVAL_MINUTES for minutes in HORIZONS_MINUTES)
LONGEST_HORIZON = max(HORIZONS)
# The recent readings a forecast looks at, including the one at the forecast time.
LOOKBACK = READINGS_PER_HOUR

# Accepted speeds end at 100 mph, so no forecast may exceed it.
HIGHEST_SPEED_KMH = 160.9344

INTERVAL_LEVEL = 0.8
QUANTILES = (0.1, 0.9)


@dataclass(frozen=True)
class Settings:
    """Everything that changes results. docs/forecasting.md explains the choices."""

    seed: int = 42
    threads: int = 8
    # Training starts after these days, when earlier weeks can supply a profile.
    warm_up_days: int = 28
    training_windows: int = 1_000_000
    forest_windows: int = 250_000
    tuning_windows: int = 200_000
    tuning_validation_windows: int = 150_000
    folds: int = 3
    fold_days: int = 14
    trials: int = 20
    longest_boosting: int = 800
    patience: int = 40
    explained_windows: int = 10_000
    chunk_windows: int = 150_000

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def warm_up_readings(self) -> int:
        return self.warm_up_days * READINGS_PER_DAY


@dataclass(frozen=True)
class ForecastPaths:
    """Generated files. The data folder is ignored by Git.

    Every combination of data and settings has a run folder of its own, so results of
    different runs never mix and an interrupted run can continue.
    """

    root: Path = PROJECT_ROOT / "data" / "forecasting"
    run_id: str = ""

    @property
    def run(self) -> Path:
        return self.root / "runs" / self.run_id

    @property
    def package(self) -> Path:
        return self.root / "models" / f"{MODEL_NAME}-{MODEL_VERSION}"

    @property
    def report(self) -> Path:
        return self.root / "report"

    @property
    def log(self) -> Path:
        return self.root / "logs" / "forecasting.log"

    @property
    def test_log(self) -> Path:
        return self.root / "test-evaluations.json"

    @property
    def tracking(self) -> Path:
        return self.root / "mlflow.db"

    @property
    def tracking_artifacts(self) -> Path:
        return self.root / "mlartifacts"
