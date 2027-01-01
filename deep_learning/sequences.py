"""Builds the inputs of the networks: one short sequence per window.

A sequence has one step every five minutes, from 55 minutes before the forecast time to two
hours after it. Steps after the forecast time hold no readings of that time. They only say
what is known in advance: the calendar, the usual speed and the speeds one day and one week
before. All values come from the sensor itself. Neighbouring sensors are not used.
"""

from dataclasses import dataclass

import numpy as np

from data_pipeline.dataset import READINGS_PER_DAY
from forecasting.config import HORIZONS, LONGEST_HORIZON, LOOKBACK
from forecasting.datasets import Windows
from forecasting.features import SLOTS, SMOOTHING, FeatureBuilder

STEPS = np.arange(1 - LOOKBACK, LONGEST_HORIZON + 1)
PAST = STEPS <= 0
# Position of each forecast horizon in the sequence
TARGET_STEPS = tuple(LOOKBACK - 1 + horizon for horizon in HORIZONS)

# Speeds are differences from the latest speed, like the value to be forecast.
SPEED_CHANNELS = ("reading", "yesterday", "last_week", "usual_speed")
CONSTANT_CHANNELS = ("latest_speed", "free_flow")
SCALED_CHANNELS = SPEED_CHANNELS + CONSTANT_CHANNELS
TIME_CHANNELS = (
    "day_sin",
    "day_cos",
    "week_sin",
    "week_cos",
    "weekend",
    "holiday",
    "position",
)
CHANNELS = (
    *SCALED_CHANNELS,
    *(f"{name}_known" for name in SPEED_CHANNELS),
    *TIME_CHANNELS,
)


def smooth(speed: np.ndarray) -> np.ndarray:
    """Average each reading with the two before and after it, leaving out missing ones."""
    known = np.isfinite(speed)
    filled = np.where(known, speed, 0).astype(np.float32)
    total, count = filled.copy(), known.astype(np.float32)
    for distance in range(1, SMOOTHING + 1):
        for source, target in (
            (slice(None, -distance), slice(distance, None)),
            (slice(distance, None), slice(None, -distance)),
        ):
            total[target] += filled[source]
            count[target] += known[source]
    return np.divide(total, count, out=np.full_like(total, np.nan), where=count > 0)


@dataclass(frozen=True)
class Scaling:
    """Average and spread of the inputs and size of the changes, from training windows."""

    mean: np.ndarray
    spread: np.ndarray
    change: np.ndarray

    def to_dict(self) -> dict[str, list[float]]:
        return {name: getattr(self, name).tolist() for name in ("mean", "spread", "change")}

    @classmethod
    def from_dict(cls, values: dict[str, list[float]]) -> "Scaling":
        return cls(
            **{
                name: np.array(values[name], dtype=np.float32)
                for name in ("mean", "spread", "change")
            }
        )


class SequenceBuilder:
    """Cuts sequences out of the readings when they are needed, which saves memory."""

    def __init__(self, builder: FeatureBuilder) -> None:
        self.builder = builder
        self.smoothed = smooth(builder.panel.speed)
        calendar = builder.panel.calendar
        day = 2 * np.pi * (calendar.slot % READINGS_PER_DAY) / READINGS_PER_DAY
        week = 2 * np.pi * calendar.slot / SLOTS
        self.times = np.stack(
            [
                np.sin(day),
                np.cos(day),
                np.sin(week),
                np.cos(week),
                calendar.weekday >= 5,
                calendar.holiday,
            ],
            axis=1,
        ).astype(np.float32)

    def get_earlier(self, rows: np.ndarray, columns: np.ndarray, days: int) -> np.ndarray:
        times = self.builder.find_same_time(rows, days)
        values = self.smoothed[np.maximum(times, 0), columns]
        return np.where(times >= 0, values, np.float32(np.nan))

    def build_raw(self, windows: Windows) -> tuple[np.ndarray, np.ndarray]:
        """Return the values before scaling, empty where unknown, and the latest speeds."""
        builder = self.builder
        rows, columns = windows.rows[:, None] + STEPS, windows.columns[:, None]
        # Only the steps up to the forecast time are read at all.
        reading = np.full(rows.shape, np.nan, dtype=np.float32)
        reading[:, PAST] = builder.get_speed(rows[:, PAST], columns)
        latest = builder.get_latest(windows)
        entry = builder.statistics.get_entry(builder.panel.calendar.week[windows.rows])
        free_flow = builder.statistics.free_flow[entry, windows.columns]

        raw = np.empty((len(windows), len(STEPS), len(CHANNELS)), dtype=np.float32)
        speeds = (
            reading,
            self.get_earlier(rows, columns, 1),
            self.get_earlier(rows, columns, 7),
            builder.get_profile(rows, columns),
        )
        for number, values in enumerate(speeds):
            raw[:, :, number] = values - latest[:, None]
            raw[:, :, len(SCALED_CHANNELS) + number] = np.isfinite(values)
        raw[:, :, len(SPEED_CHANNELS)] = latest[:, None]
        raw[:, :, len(SPEED_CHANNELS) + 1] = (free_flow - latest)[:, None]
        first = len(CHANNELS) - len(TIME_CHANNELS)
        raw[:, :, first:-1] = self.times[rows]
        raw[:, :, -1] = STEPS / LONGEST_HORIZON
        return raw, latest

    def build(self, windows: Windows, scaling: Scaling) -> tuple[np.ndarray, np.ndarray]:
        """Return the inputs of the networks and the latest speeds."""
        raw, latest = self.build_raw(windows)
        count = len(SCALED_CHANNELS)
        scaled = (raw[:, :, :count] - scaling.mean) / scaling.spread
        raw[:, :, :count] = np.nan_to_num(scaled, nan=0, posinf=0, neginf=0)
        return raw, latest

    def get_changes(self, windows: Windows) -> np.ndarray:
        """Return the change from the latest speed at each horizon, empty where missing."""
        rows = windows.rows[:, None] + np.array(HORIZONS)
        target = self.builder.panel.speed[rows, windows.columns[:, None]]
        return target - self.builder.get_latest(windows)[:, None]

    def fit_scaling(self, windows: Windows, chunk: int) -> Scaling:
        """Measure average and spread. The caller passes training windows only."""
        channels, horizons = len(SCALED_CHANNELS), len(HORIZONS)
        count, total, squares = (np.zeros(channels) for _ in range(3))
        size, known_changes = np.zeros(horizons), np.zeros(horizons)
        for start in range(0, len(windows), chunk):
            part = windows[start : start + chunk]
            values = self.build_raw(part)[0][:, :, :channels].astype(np.float64)
            count += np.isfinite(values).sum(axis=(0, 1))
            total += np.nansum(values, axis=(0, 1))
            squares += np.nansum(values**2, axis=(0, 1))
            changes = np.abs(self.get_changes(part)).astype(np.float64)
            size += np.nansum(changes, axis=0)
            known_changes += np.isfinite(changes).sum(axis=0)
        mean = total / count
        spread = np.sqrt(np.maximum(squares / count - mean**2, 1e-6))
        return Scaling(
            mean.astype(np.float32),
            spread.astype(np.float32),
            (size / known_changes).astype(np.float32),
        )
