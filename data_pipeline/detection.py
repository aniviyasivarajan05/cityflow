"""Finds unusual patterns in speeds. Arrays have one row per time, one column per sensor."""

import numpy as np
import pandas as pd

from data_pipeline.dataset import READINGS_PER_DAY, READINGS_PER_HOUR

# No reading in a normal freeway flow is expected above this. PEMS-BAY peaks at 85.1.
MAX_SPEED_MPH = 100.0

# Speeds are reported to 0.1 mph. A value repeats once in 6% of cases and rarely more
# than a few times, so an hour without any change means that the reading is stuck.
FLAT_LIMIT = READINGS_PER_HOUR

NETWORK_REPEAT_SHARE = 0.9


def get_run_positions(values: np.ndarray) -> np.ndarray:
    """Return how many times in a row each value has occurred so far, from 1."""
    rows = np.arange(len(values))[:, None]
    starts = np.ones(values.shape, dtype=bool)
    starts[1:] = values[1:] != values[:-1]
    return rows - np.maximum.accumulate(np.where(starts, rows, 0), axis=0) + 1


def find_flat(values: np.ndarray) -> np.ndarray:
    """Mark the readings after the first hour of an unchanged value.

    Earlier readings stay unmarked, since they could not be recognised at the time.
    """
    return get_run_positions(values) > FLAT_LIMIT


def find_out_of_range(values: np.ndarray) -> np.ndarray:
    return (values < 0) | (values > MAX_SPEED_MPH)


def find_repeated_days(values: np.ndarray, local_index: pd.DatetimeIndex) -> np.ndarray:
    """Mark whole local days that copy an earlier day of the same sensor exactly."""
    repeated = np.zeros(values.shape, dtype=bool)
    seen: set[tuple[int, bytes]] = set()
    days = local_index.normalize()
    for day in days.unique():
        rows = np.flatnonzero(days == day)
        if len(rows) != READINGS_PER_DAY:
            continue
        for column in range(values.shape[1]):
            profile = values[rows, column]
            if np.isnan(profile).any():
                continue
            key = (column, profile.tobytes())
            if key in seen:
                repeated[rows, column] = True
            seen.add(key)
    return repeated


def find_network_repeats(values: np.ndarray) -> np.ndarray:
    """Mark times at which almost every sensor repeats its previous reading."""
    repeats = np.zeros(len(values), dtype=bool)
    share = (values[1:] == values[:-1]).mean(axis=1)
    repeats[1:] = share >= NETWORK_REPEAT_SHARE
    return repeats
