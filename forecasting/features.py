"""Builds model inputs from the readings up to the forecast time.

Historical statistics use training data only. For a forecast time inside the training
period they are limited further, to the weeks before it, so that no training example sees
its own target or anything later.
"""

from dataclasses import dataclass

import numpy as np

from data_pipeline.analysis import calculate_free_flow
from data_pipeline.config import Rules
from data_pipeline.dataset import INTERVAL_MINUTES, READINGS_PER_DAY
from forecasting.config import HORIZONS, LOOKBACK
from forecasting.datasets import Panel, Windows

SLOTS = 7 * READINGS_PER_DAY
# Neighbouring steps are averaged, because a single step has only a few weeks of readings.
SMOOTHING = 2
MIN_PROFILE_READINGS = 10
LAGS = (0, 1, 2, 3, 4, 6, 9, 11)
NEIGHBOUR_READINGS = 3


def add_neighbouring_slots(values: np.ndarray) -> np.ndarray:
    """Add up each step of the week with the steps around it."""
    total = values.copy()
    for distance in range(1, SMOOTHING + 1):
        total[:, distance:] += values[:, :-distance]
        total[:, :-distance] += values[:, distance:]
    return total


@dataclass(frozen=True)
class Statistics:
    """Entry `w` of each table uses the training weeks before week `w`.

    The last entry uses the whole training period. It applies to every later week.
    """

    free_flow: np.ndarray  # Entry and sensor
    profile: np.ndarray  # Entry, step of the week and sensor

    def get_entry(self, weeks: np.ndarray) -> np.ndarray:
        return np.minimum(weeks, len(self.profile) - 1)

    @property
    def final(self) -> "Statistics":
        return Statistics(self.free_flow[-1:], self.profile[-1:])


def build_statistics(panel: Panel) -> Statistics:
    start, end = panel.periods["train"]
    speed = panel.speed[start:end]
    slots, weeks = panel.calendar.slot[start:end], panel.calendar.week[start:end]
    count = int(weeks[-1]) + 1
    sensors = speed.shape[1]

    sums = np.zeros((count + 1, SLOTS, sensors), dtype=np.float32)
    readings = np.zeros((count + 1, SLOTS, sensors), dtype=np.float32)
    known = np.isfinite(speed)
    # Stored one week later, so that the running total excludes the week itself.
    np.add.at(sums, (weeks + 1, slots), np.where(known, speed, 0))
    np.add.at(readings, (weeks + 1, slots), known)
    sums = np.cumsum(add_neighbouring_slots(sums), axis=0)
    readings = np.cumsum(add_neighbouring_slots(readings), axis=0)
    enough = readings >= MIN_PROFILE_READINGS
    profile = np.divide(sums, readings, out=np.full_like(sums, np.nan), where=enough)

    free_flow = np.full((count + 1, sensors), np.nan, dtype=np.float32)
    hours = panel.calendar.hour[start:end]
    for week in range(1, count + 1):
        before = weeks < week
        free_flow[week] = calculate_free_flow(speed[before], hours[before], Rules())
    return Statistics(free_flow, profile)


def average(values: np.ndarray) -> np.ndarray:
    """Average the known values of each row. The result is missing if there are none."""
    known = np.isfinite(values)
    count = known.sum(axis=1)
    total = np.where(known, values, 0).sum(axis=1)
    return np.divide(
        total, count, out=np.full(len(values), np.nan, np.float32), where=count > 0
    )


def take_latest(values: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return the first known value of each row, ordered from new to old, and its age."""
    age = np.isfinite(values).argmax(axis=1)
    return np.take_along_axis(values, age[:, None], axis=1)[:, 0], age


def get_minutes(readings: int) -> int:
    return readings * INTERVAL_MINUTES


NEIGHBOUR_NAMES = (
    "nearest_speed",
    "second_speed",
    "mean_speed",
    "mean_ratio",
    "change_15",
    "missing_share",
)
COMMON_NAMES = (
    "latest_speed",
    "latest_age_minutes",
    *(f"speed_{get_minutes(lag)}_min_ago" for lag in LAGS),
    "mean_15",
    "mean_30",
    "mean_60",
    "std_60",
    "min_60",
    "max_60",
    "observed_60",
    "change_15",
    "change_30",
    "change_55",
    "free_flow",
    "speed_ratio",
    "profile_now",
    "deviation_from_profile",
    "yesterday_now",
    "last_week_now",
    "lanes",
    *(f"{side}_{name}" for side in ("upstream", "downstream") for name in NEIGHBOUR_NAMES),
)
TARGET_NAMES = (
    "profile_at_target",
    "profile_change",
    "yesterday_at_target",
    "last_week_at_target",
    "hour",
    "hour_sin",
    "hour_cos",
    "weekday",
    "weekend",
    "holiday",
)
FEATURE_NAMES = COMMON_NAMES + TARGET_NAMES


class FeatureBuilder:
    def __init__(self, panel: Panel, statistics: Statistics) -> None:
        self.panel = panel
        self.statistics = statistics
        # The extra column stands for a neighbour that does not exist.
        gap = np.full((len(panel.speed), 1), np.nan, dtype=np.float32)
        self.speed = np.hstack([panel.speed, gap])
        self.free_flow = np.pad(
            statistics.free_flow, ((0, 0), (0, 1)), constant_values=np.nan
        )

    def get_speed(self, rows: np.ndarray, columns: np.ndarray) -> np.ndarray:
        values = self.speed[np.maximum(rows, 0), columns]
        return np.where(rows >= 0, values, np.float32(np.nan))

    def get_profile(self, rows: np.ndarray, columns: np.ndarray) -> np.ndarray:
        calendar = self.panel.calendar
        entry = self.statistics.get_entry(calendar.week[rows])
        return self.statistics.profile[entry, calendar.slot[rows], columns]

    def find_same_time(self, rows: np.ndarray, days: int) -> np.ndarray:
        """Return the rows with the same local time some days earlier."""
        offset = self.panel.calendar.offset
        earlier = rows - days * READINGS_PER_DAY
        return earlier + offset[rows] - offset[np.maximum(earlier, 0)]

    def get_speed_around(self, rows: np.ndarray, columns: np.ndarray, days: int) -> np.ndarray:
        around = np.arange(-SMOOTHING, SMOOTHING + 1)
        times = self.find_same_time(rows, days)[:, None] + around
        return average(self.get_speed(times, columns[:, None]))

    def get_latest(self, windows: Windows) -> np.ndarray:
        times = windows.rows[:, None] - np.arange(LOOKBACK)
        return take_latest(self.get_speed(times, windows.columns[:, None]))[0]

    def get_target(self, windows: Windows, horizon: int) -> np.ndarray:
        return self.panel.speed[windows.rows + horizon, windows.columns]

    def describe_neighbours(self, windows: Windows, neighbours: np.ndarray) -> list[np.ndarray]:
        columns = neighbours[windows.columns]
        times = windows.rows[:, None] - np.arange(2 * NEIGHBOUR_READINGS)
        recent = np.stack(
            [self.get_speed(times, columns[:, [number]]) for number in range(columns.shape[1])],
            axis=1,
        )
        count, sides, _ = recent.shape
        now, before = (
            take_latest(part.reshape(count * sides, -1))[0].reshape(count, sides)
            for part in (
                recent[:, :, :NEIGHBOUR_READINGS],
                recent[:, :, NEIGHBOUR_READINGS:],
            )
        )
        entry = self.statistics.get_entry(self.panel.calendar.week[windows.rows])
        return [
            now[:, 0],
            now[:, 1],
            average(now),
            average(now / self.free_flow[entry[:, None], columns]),
            average(now - before),
            np.isnan(now).mean(axis=1),
        ]

    def build_common(self, windows: Windows) -> list[np.ndarray]:
        rows, columns = windows.rows, windows.columns
        recent = self.get_speed(rows[:, None] - np.arange(LOOKBACK), columns[:, None])
        latest, age = take_latest(recent)
        mean = average(recent)
        known = np.isfinite(recent)
        entry = self.statistics.get_entry(self.panel.calendar.week[rows])
        free_flow = self.statistics.free_flow[entry, columns]
        profile = self.get_profile(rows, columns)
        network = self.panel.network
        return [
            latest,
            age * INTERVAL_MINUTES,
            *(recent[:, lag] for lag in LAGS),
            average(recent[:, :3]),
            average(recent[:, :6]),
            mean,
            np.sqrt(average((recent - mean[:, None]) ** 2)),
            np.where(known, recent, np.inf).min(axis=1),
            np.where(known, recent, -np.inf).max(axis=1),
            known.sum(axis=1),
            latest - recent[:, 3],
            latest - recent[:, 6],
            latest - recent[:, 11],
            free_flow,
            latest / free_flow,
            profile,
            latest - profile,
            self.get_speed_around(rows, columns, 1),
            self.get_speed_around(rows, columns, 7),
            network.lanes[columns],
            *self.describe_neighbours(windows, network.upstream),
            *self.describe_neighbours(windows, network.downstream),
        ]

    def build_target(self, windows: Windows, horizon: int) -> list[np.ndarray]:
        calendar, columns = self.panel.calendar, windows.columns
        rows = windows.rows + horizon
        profile = self.get_profile(rows, columns)
        hour, weekday = calendar.hour[rows], calendar.weekday[rows]
        angle = 2 * np.pi * hour / 24
        return [
            profile,
            profile - self.get_profile(windows.rows, columns),
            self.get_speed_around(rows, columns, 1),
            self.get_speed_around(rows, columns, 7),
            hour,
            np.sin(angle),
            np.cos(angle),
            weekday,
            weekday >= 5,
            calendar.holiday[rows],
        ]


class FeatureMatrix:
    """Inputs of a set of windows. Only the last columns depend on the horizon."""

    def __init__(self, builder: FeatureBuilder, windows: Windows, chunk: int) -> None:
        self.builder, self.windows, self.chunk = builder, windows, chunk
        self.values = np.empty((len(windows), len(FEATURE_NAMES)), dtype=np.float32)
        for part in self.list_parts():
            for number, column in enumerate(builder.build_common(windows[part])):
                self.values[part, number] = column
        self.latest = self.values[:, 0].copy()

    def list_parts(self) -> list[slice]:
        return [
            slice(start, start + self.chunk) for start in range(0, len(self.windows), self.chunk)
        ]

    def set_horizon(self, horizon: int) -> np.ndarray:
        if horizon not in HORIZONS:
            raise ValueError(f"{horizon} is not a forecast horizon")
        for part in self.list_parts():
            columns = self.builder.build_target(self.windows[part], horizon)
            for number, column in enumerate(columns, start=len(COMMON_NAMES)):
                self.values[part, number] = column
        return self.values

    def get_change(self, horizon: int) -> np.ndarray:
        """Return the value that models learn: the change from the latest speed."""
        return self.builder.get_target(self.windows, horizon) - self.latest
