"""Prepares the readings as they were known at each moment.

The pipeline corrects some readings with hindsight, for example by filling short gaps. A
detector must not profit from that, so it starts again from the values of the source.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from data_pipeline.config import Paths, Rules
from data_pipeline.dataset import KMH_PER_MPH
from data_pipeline.detection import find_flat, find_out_of_range
from data_pipeline.storage.parquet import list_partitions
from forecasting.datasets import Calendar, Network, Panel, load_panel

FAULTS = ("missing_data", "stuck_sensor")


@dataclass(frozen=True)
class Stream:
    """One row for each time and one column for each sensor, in km/h."""

    index: pd.DatetimeIndex
    received: np.ndarray  # Every speed that arrived, including those of stuck sensors
    speed: np.ndarray  # Empty where the reading is missing or stuck
    missing: np.ndarray
    stuck: np.ndarray
    # Days that copy another day are left out. This is known only afterwards, so it limits
    # which days are examined and is never used to judge a reading.
    examined: np.ndarray
    network: Network
    calendar: Calendar
    periods: dict[str, tuple[int, int]]
    version: str


def judge_readings(
    source_mph: np.ndarray, hours: np.ndarray, rules: Rules
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return the usable speeds and mark missing and stuck readings.

    Every decision uses the reading and those before it. A stuck sensor is recognised after an
    hour without any change, except in steady night traffic.
    """
    lost = ~np.isfinite(source_mph) | (source_mph == 0)
    values = np.where(lost, np.nan, source_mph)
    missing = lost | find_out_of_range(values)
    values = np.where(missing, np.nan, values)
    stuck = find_flat(values, hours, rules) & ~missing
    speed = np.where(stuck, np.nan, values * KMH_PER_MPH).astype(np.float32)
    return speed, missing, stuck


def build_stream(panel: Panel, source_mph: np.ndarray, rules: Rules | None = None) -> Stream:
    hours = panel.calendar.hour[: len(panel.index)]
    speed, missing, stuck = judge_readings(source_mph, hours, rules or Rules())
    return Stream(
        index=panel.index,
        received=np.where(missing, np.nan, source_mph * KMH_PER_MPH).astype(np.float32),
        speed=speed,
        missing=missing,
        stuck=stuck,
        examined=~panel.duplicated,
        network=panel.network,
        calendar=panel.calendar,
        periods=panel.periods,
        version=panel.version,
    )


def read_source(paths: Paths, sensors: int) -> np.ndarray:
    """Speeds of the source in miles per hour, before any correction."""
    blocks = []
    for file in list_partitions(paths):
        with pq.ParquetFile(file) as parquet:
            values = parquet.read(columns=["source_speed_mph"])["source_speed_mph"].to_numpy()
        blocks.append(values.reshape(sensors, -1).T.astype(np.float32))
    return np.concatenate(blocks)


def load_history(paths: Paths | None = None) -> tuple[Panel, np.ndarray]:
    """Return the cleaned readings, for learning, and the values of the source."""
    paths = paths or Paths()
    panel = load_panel(paths)
    return panel, read_source(paths, len(panel.network.sensor_ids))
