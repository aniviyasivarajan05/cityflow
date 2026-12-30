"""Loads the readings and decides which windows are used for training and scoring.

A window is one sensor at one forecast time: the hour of readings up to that time and the
two hours after it. Arrays have one row per time and one column per sensor, in km/h.
"""

import hashlib
import json
from dataclasses import dataclass, replace

import numpy as np
import pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar

from data_pipeline.config import Paths, Rules
from data_pipeline.dataset import (
    INTERVAL_MINUTES,
    KMH_PER_MPH,
    READINGS_PER_DAY,
    TIMEZONE,
)
from data_pipeline.storage.parquet import list_partitions, read_readings
from data_pipeline.usability import count_ahead, find_usable_windows
from forecasting.config import LONGEST_HORIZON, LOOKBACK, Settings
from forecasting.errors import ForecastingError

NEIGHBOURS = 3
PERIODS = ("train", "validation", "test")


@dataclass(frozen=True)
class Calendar:
    """Local time of each row, continued past the last reading for forecast targets."""

    slot: np.ndarray  # Five-minute step of the week, from Monday 00:00
    week: np.ndarray  # Weeks since the first Monday
    offset: np.ndarray  # Difference from UTC in readings
    holiday: np.ndarray
    date: np.ndarray

    @property
    def weekday(self) -> np.ndarray:
        return self.slot // READINGS_PER_DAY

    @property
    def hour(self) -> np.ndarray:
        return self.slot % READINGS_PER_DAY * INTERVAL_MINUTES / 60


def build_calendar(index: pd.DatetimeIndex) -> Calendar:
    step = pd.Timedelta(minutes=INTERVAL_MINUTES)
    after = pd.date_range(index[-1] + step, periods=LONGEST_HORIZON, freq=step)
    utc = index.append(after.as_unit(index.unit))
    local = utc.tz_convert(TIMEZONE).tz_localize(None)
    dates = local.normalize()
    monday = dates - pd.to_timedelta(local.day_of_week, unit="D")
    holidays = USFederalHolidayCalendar().holidays(dates[0], dates[-1])
    minutes = local.hour * 60 + local.minute
    return Calendar(
        slot=(local.day_of_week * READINGS_PER_DAY + minutes // INTERVAL_MINUTES).to_numpy(
            np.int32
        ),
        week=((monday - monday[0]).days // 7).to_numpy(np.int32),
        offset=np.asarray((local - utc.tz_localize(None)) / step).round().astype(np.int32),
        holiday=dates.isin(holidays),
        date=dates.to_numpy(),
    )


@dataclass(frozen=True)
class Network:
    """Facts about the sensors. Neighbours are column numbers, or -1 if there is none."""

    sensor_ids: list[str]
    lanes: np.ndarray
    upstream: np.ndarray
    downstream: np.ndarray


@dataclass(frozen=True)
class Panel:
    index: pd.DatetimeIndex
    speed: np.ndarray  # Missing wherever a reading may not be used
    duplicated: np.ndarray
    network: Network
    calendar: Calendar
    periods: dict[str, tuple[int, int]]
    version: str

    def with_speed(self, speed: np.ndarray) -> "Panel":
        return replace(self, speed=speed)


def find_neighbours(
    origins: np.ndarray, targets: np.ndarray, weights: np.ndarray, sensors: int
) -> np.ndarray:
    """Return the closest origins of each target, by weight and then by number."""
    neighbours = np.full((sensors, NEIGHBOURS), -1, dtype=np.int32)
    order = np.lexsort((origins, -weights, targets))
    found = np.zeros(sensors, dtype=int)
    for edge in order:
        target = targets[edge]
        if found[target] < NEIGHBOURS:
            neighbours[target, found[target]] = origins[edge]
            found[target] += 1
    return neighbours


def build_network(
    sensor_ids: list[str], sensors: pd.DataFrame, connections: pd.DataFrame
) -> Network:
    """Connections follow the direction of travel, so their origins are upstream."""
    sensors = sensors.set_index("sensor_id").loc[sensor_ids]
    column = {sensor: number for number, sensor in enumerate(sensor_ids)}
    start = connections["from_sensor_id"].map(column).to_numpy()
    end = connections["to_sensor_id"].map(column).to_numpy()
    freeway, direction = sensors["freeway"].to_numpy(), sensors["direction"].to_numpy()
    # The two directions of one freeway share no traffic, however close they are.
    kept = (freeway[start] != freeway[end]) | (direction[start] == direction[end])
    start, end = start[kept], end[kept]
    weights = connections["weight"].to_numpy()[kept]
    return Network(
        sensor_ids=sensor_ids,
        lanes=sensors["lanes"].to_numpy(np.float32),
        upstream=find_neighbours(start, end, weights, len(sensor_ids)),
        downstream=find_neighbours(end, start, weights, len(sensor_ids)),
    )


def get_data_version(paths: Paths) -> str:
    """Identify the content of all files that the forecasts depend on."""
    digest = hashlib.sha256()
    for file in [*list_partitions(paths), paths.sensors, paths.connections, paths.splits]:
        with file.open("rb") as content:
            digest.update(hashlib.file_digest(content, "sha256").digest())
    return digest.hexdigest()[:12]


def load_panel(paths: Paths | None = None) -> Panel:
    paths = paths or Paths()
    readings = read_readings(paths)
    splits = json.loads(paths.splits.read_text(encoding="utf-8"))
    periods = {}
    for name in PERIODS:
        first, last = (pd.Timestamp(splits[name][key]) for key in ("start_utc", "end_utc"))
        start, end = readings.index.get_indexer([first, last])
        if start < 0 or end < start:
            raise ForecastingError(f"The {name} period does not match the readings")
        periods[name] = (int(start), int(end) + 1)
    if not (np.diff(readings.index.asi8) == np.diff(readings.index.asi8[:2])).all():
        raise ForecastingError("The readings are not evenly spaced in time")

    # Filled readings are left out of the inputs as well. A gap is only filled if it turns
    # out to be short, so a filled value would reveal something about the time after it.
    speed = np.where(readings.usable_target, readings.speed * KMH_PER_MPH, np.nan)
    return Panel(
        index=readings.index,
        speed=speed.astype(np.float32),
        duplicated=readings.duplicated,
        network=build_network(
            readings.sensor_ids,
            pd.read_parquet(paths.sensors),
            pd.read_parquet(paths.connections),
        ),
        calendar=build_calendar(readings.index),
        periods=periods,
        version=get_data_version(paths),
    )


@dataclass(frozen=True)
class Windows:
    rows: np.ndarray
    columns: np.ndarray

    def __len__(self) -> int:
        return len(self.rows)

    def __getitem__(self, chosen: slice | np.ndarray) -> "Windows":
        return Windows(self.rows[chosen], self.columns[chosen])


def find_windows(panel: Panel, free_flow: np.ndarray) -> np.ndarray:
    """Mark the forecast times that every model is trained or scored on.

    On top of the pipeline's rule, a window needs one usable reading in its last hour and a
    sensor whose free-flow speed is known from training data.
    """
    known = np.isfinite(panel.speed)
    rules = Rules(input_readings=LOOKBACK, horizon_readings=LONGEST_HORIZON)
    usable = find_usable_windows(
        known, panel.duplicated, list(panel.periods.values()), rules
    )
    usable[LOOKBACK - 1 :] &= count_ahead(known, LOOKBACK) > 0
    usable[: LOOKBACK - 1] = False
    return usable & np.isfinite(free_flow)


def list_windows(usable: np.ndarray, start: int, end: int) -> Windows:
    """List the windows whose forecast times lie from `start` up to but not at `end`."""
    rows, columns = np.nonzero(usable[start:end])
    return Windows((rows + start).astype(np.int32), columns.astype(np.int32))


def sample(windows: Windows, count: int, seed: int) -> Windows:
    """Draw windows at random and keep them in order of time."""
    if len(windows) <= count:
        return windows
    chosen = np.random.default_rng(seed).choice(len(windows), count, replace=False)
    return windows[np.sort(chosen)]


def list_training_windows(panel: Panel, usable: np.ndarray, settings: Settings) -> Windows:
    start, end = panel.periods["train"]
    return list_windows(usable, start + settings.warm_up_readings, end)


def build_folds(
    panel: Panel, usable: np.ndarray, settings: Settings
) -> list[tuple[Windows, Windows]]:
    """Split the end of the training period into consecutive validation blocks.

    Each block is preceded by its training windows. These end early enough for their last
    target to lie before the block.
    """
    start, end = panel.periods["train"]
    length = settings.fold_days * READINGS_PER_DAY
    folds = []
    for number in range(settings.folds, 0, -1):
        first = end - number * length
        folds.append(
            (
                list_windows(
                    usable, start + settings.warm_up_readings, first - LONGEST_HORIZON
                ),
                list_windows(usable, first, first + length),
            )
        )
    return folds
