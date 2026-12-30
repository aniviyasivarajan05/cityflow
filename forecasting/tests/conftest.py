import numpy as np
import pandas as pd
import pytest

from forecasting.config import Settings
from forecasting.datasets import Network, Panel, build_calendar

SENSORS = 4
DAYS = 91


@pytest.fixture(scope="session")
def panel() -> Panel:
    """Thirteen weeks at four sensors in a row, with a rush hour of varying strength."""
    rng = np.random.default_rng(1)
    index = pd.date_range("2017-01-01 08:00", periods=DAYS * 288, freq="5min", tz="UTC")
    calendar = build_calendar(index)
    hour = calendar.hour[: len(index)]
    weekday = calendar.weekday[: len(index)]
    strength = rng.uniform(20, 60, DAYS + 1)[np.arange(len(index)) // 288]
    rush = np.exp(-(((hour - 17) / 1.5) ** 2)) * (weekday < 5) * strength
    speed = np.stack([105 + sensor - np.roll(rush, 3 * sensor) for sensor in range(SENSORS)], 1)
    speed = (speed + rng.normal(0, 1.5, speed.shape)).astype(np.float32)
    speed[rng.random(speed.shape) < 0.002] = np.nan
    before, after = np.arange(-1, SENSORS - 1), np.append(np.arange(1, SENSORS), -1)
    gap = np.full(SENSORS, -1)
    return Panel(
        index=index,
        speed=speed,
        duplicated=np.zeros(speed.shape, dtype=bool),
        network=Network(
            sensor_ids=[str(1001 + number) for number in range(SENSORS)],
            lanes=np.full(SENSORS, 4, dtype=np.float32),
            upstream=np.stack([before, gap, gap], 1).astype(np.int32),
            downstream=np.stack([after, gap, gap], 1).astype(np.int32),
        ),
        calendar=calendar,
        periods={
            "train": (0, 63 * 288),
            "validation": (63 * 288, 77 * 288),
            "test": (77 * 288, DAYS * 288),
        },
        version="synthetic",
    )


@pytest.fixture(scope="session")
def settings() -> Settings:
    return Settings(
        threads=2,
        warm_up_days=21,
        training_windows=8_000,
        forest_windows=2_000,
        tuning_windows=3_000,
        tuning_validation_windows=2_000,
        folds=2,
        fold_days=7,
        trials=2,
        longest_boosting=40,
        patience=10,
        explained_windows=200,
        chunk_windows=1_500,
    )
