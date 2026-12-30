from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from data_pipeline.config import Paths
from data_pipeline.sources import RawData

SENSOR_IDS = ["1001", "1002", "1003"]


def build_speeds(start: str, periods: int) -> pd.DataFrame:
    """Local five-minute speeds in which no value repeats and no day is copied."""
    index = pd.date_range(start, periods=periods, freq="5min", unit="us")
    steps = np.arange(periods)[:, None] + np.arange(len(SENSOR_IDS))
    wave = 60 + 5 * np.sin(steps / 7) + (steps % 2)
    return pd.DataFrame(np.round(wave, 6), index=index, columns=SENSOR_IDS)


def build_raw(speeds: pd.DataFrame) -> RawData:
    count = len(SENSOR_IDS)
    sensors = pd.DataFrame(
        {
            "sensor_id": SENSOR_IDS[::-1],
            "Name": ["First, north", None, "Third"],
            "Fwy": [101] * count,
            "Dir": ["N"] * count,
            "Type": ["ML"] * count,
            "Lanes": [4] * count,
            "Length": [0.5] * count,
            "Abs_PM": [1.0, 2.0, 3.0],
            "Latitude": [37.1, 37.2, 37.3],
            "Longitude": [-121.9, -121.8, -121.7],
        }
    )
    weights = np.array([[1.0, 0.5, 0.0], [0.25, 1.0, 0.0], [0.0, 0.75, 1.0]])
    return RawData(speeds, sensors, SENSOR_IDS, weights)


@pytest.fixture
def make_speeds() -> Callable[[str, int], pd.DataFrame]:
    return build_speeds


@pytest.fixture
def make_raw() -> Callable[[pd.DataFrame], RawData]:
    return build_raw


@pytest.fixture
def paths(tmp_path: Path) -> Paths:
    return Paths(tmp_path)
