"""Finds unusual patterns in speeds. Arrays have one row per time, one column per sensor."""

import numpy as np
import pandas as pd

from data_pipeline.config import Rules
from data_pipeline.dataset import INTERVAL_MINUTES, READINGS_PER_DAY, READINGS_PER_HOUR

# No reading in a normal freeway flow is expected above this. PEMS-BAY peaks at 85.1.
MAX_SPEED_MPH = 100.0

# Free-flowing freeway traffic runs close to the 65 mph limit.
FREE_FLOW_RANGE_MPH = (55, 80)

NETWORK_REPEAT_SHARE = 0.9

# Almost all days share either under half of their readings with every earlier day of the
# sensor or over 94% with one of them. A few partial copies lie between.
COPY_SHARE = 0.9
# Allows for the day with 23 hours when clocks go forward.
COPY_MIN_READINGS = READINGS_PER_DAY - READINGS_PER_HOUR
PARTIAL_COPY_SHARE = 0.6
# Two sensors can both be stuck at the same speed. A day with more different speeds
# than this cannot match another sensor by chance.
VARYING_SPEEDS = 5

COPY_COLUMNS = [
    "sensor_id",
    "copied_day",
    "source_sensor_id",
    "source_day",
    "match_percent",
    "different_speeds",
]


def get_run_positions(values: np.ndarray) -> np.ndarray:
    """Return how many times in a row each value has occurred so far, from 1."""
    rows = np.arange(len(values))[:, None]
    starts = np.ones(values.shape, dtype=bool)
    starts[1:] = values[1:] != values[:-1]
    return rows - np.maximum.accumulate(np.where(starts, rows, 0), axis=0) + 1


def is_night(hours: np.ndarray, rules: Rules) -> np.ndarray:
    start, end = rules.night_start_hour, rules.night_end_hour
    if start > end:
        return (hours >= start) | (hours < end)
    return (hours >= start) & (hours < end)


def find_steady_night(
    values: np.ndarray, positions: np.ndarray, hours: np.ndarray, rules: Rules
) -> np.ndarray:
    """Mark night readings in free flow whose unchanged value began the same night.

    With few vehicles on the road, some sensors repeat a speed for hours.
    """
    night = is_night(hours, rules)
    rows = np.arange(len(values))
    readings_since_dusk = rows - np.maximum.accumulate(np.where(night, -1, rows))
    began_tonight = positions <= readings_since_dusk[:, None]
    return night[:, None] & began_tonight & (values >= FREE_FLOW_RANGE_MPH[0])


def find_flat(values: np.ndarray, hours: np.ndarray, rules: Rules) -> np.ndarray:
    """Mark readings that continue a value for longer than the limit.

    Readings within the limit stay unmarked, since they could not be recognised at the
    time. Steady night traffic is never marked. `hours` holds the local hour of each row.
    """
    positions = get_run_positions(values)
    too_long = positions > rules.flat_limit_readings
    return too_long & ~find_steady_night(values, positions, hours, rules)


def find_out_of_range(values: np.ndarray) -> np.ndarray:
    return (values < 0) | (values > MAX_SPEED_MPH)


def arrange_by_day(
    values: np.ndarray, local_index: pd.DatetimeIndex
) -> tuple[pd.DatetimeIndex, np.ndarray]:
    """Return the local days and an array of day, time of day and sensor."""
    codes, days = local_index.normalize().factorize()
    slots = (local_index.hour * 60 + local_index.minute) // INTERVAL_MINUTES
    # Speeds have one decimal, so single precision keeps equal values equal.
    arranged = np.full(
        (len(days), READINGS_PER_DAY, values.shape[1]), np.nan, dtype=np.float32
    )
    arranged[codes, slots] = values
    return pd.DatetimeIndex(days), arranged


def group_varying_days(arranged: np.ndarray) -> dict[bytes, list[tuple[int, int]]]:
    """Group days and sensors that have exactly the same, varying speeds."""
    groups: dict[bytes, list[tuple[int, int]]] = {}
    for day in range(len(arranged)):
        for sensor in range(arranged.shape[2]):
            speeds = arranged[day, :, sensor]
            known = speeds[~np.isnan(speeds)]
            if len(known) < COPY_MIN_READINGS or len(np.unique(known)) <= VARYING_SPEEDS:
                continue
            groups.setdefault(speeds.tobytes(), []).append((day, sensor))
    return groups


def find_copied_days(
    values: np.ndarray, local_index: pd.DatetimeIndex, sensor_ids: list[str]
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """List copied sensor-days with their source, and separately the partial copies.

    A day is a copy if one of these holds:
    - nearly all readings equal those of an earlier day of the same sensor
    - all readings equal those of an earlier day of another sensor
    - all readings equal those of another sensor on the same day. Real traffic does not
      do this even at sensors a few metres apart, so every sensor involved is listed.
    """
    days, arranged = arrange_by_day(values, local_index)
    known = np.isfinite(arranged)
    counts = known.sum(axis=1)
    copies: dict[tuple[int, int], tuple[int, int, float]] = {}
    partial: dict[tuple[int, int], tuple[int, int, float]] = {}
    for day in range(1, len(days)):
        equal = (arranged[:day] == arranged[day]).sum(axis=1)
        # Both days must be nearly complete, so that a gap cannot create a match.
        compared = np.minimum(counts[:day], counts[day])
        share = np.where(
            compared >= COPY_MIN_READINGS, equal / np.maximum(compared, 1), 0
        )
        sources = share.argmax(axis=0)
        for sensor in np.flatnonzero(share.max(axis=0) >= PARTIAL_COPY_SHARE):
            source = int(sources[sensor])
            match = float(share[source, sensor])
            group = copies if match >= COPY_SHARE else partial
            group[day, int(sensor)] = (source, int(sensor), match)

    for members in group_varying_days(arranged).values():
        first_day, first_sensor = members[0]
        for day, sensor in members:
            if (day, sensor) in copies:
                continue
            others = [other for other in members if other[0] == day and other[1] != sensor]
            if day > first_day:
                copies[day, sensor] = (first_day, first_sensor, 1.0)
            elif others:
                copies[day, sensor] = (*others[0], 1.0)

    def build_table(group: dict[tuple[int, int], tuple[int, int, float]]) -> pd.DataFrame:
        rows = [
            (
                sensor_ids[sensor],
                days[day],
                sensor_ids[source_sensor],
                days[source],
                round(100 * share, 2),
                len(np.unique(arranged[day, known[day, :, sensor], sensor])),
            )
            for (day, sensor), (source, source_sensor, share) in sorted(group.items())
        ]
        return pd.DataFrame(rows, columns=COPY_COLUMNS)

    partial_copies = build_table(partial)
    # A partial copy of its own sensor can be an exact copy of another one.
    partial_copies["flagged"] = [key in copies for key in sorted(partial)]
    return build_table(copies), partial_copies


def mark_copied_days(
    copies: pd.DataFrame, local_index: pd.DatetimeIndex, sensor_ids: list[str]
) -> np.ndarray:
    marked = np.zeros((len(local_index), len(sensor_ids)), dtype=bool)
    columns = {sensor: column for column, sensor in enumerate(sensor_ids)}
    days = local_index.normalize()
    for day, sensors in copies.groupby("copied_day")["sensor_id"]:
        marked[np.ix_(days == day, [columns[sensor] for sensor in sensors])] = True
    return marked


def find_network_repeats(values: np.ndarray) -> np.ndarray:
    """Mark times at which almost every sensor repeats its previous reading."""
    repeats = np.zeros(len(values), dtype=bool)
    share = (values[1:] == values[:-1]).mean(axis=1)
    repeats[1:] = share >= NETWORK_REPEAT_SHARE
    return repeats
