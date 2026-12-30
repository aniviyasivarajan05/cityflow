from dataclasses import dataclass
from enum import IntEnum

import numpy as np
import pandas as pd

from data_pipeline import detection
from data_pipeline.config import Rules
from data_pipeline.dataset import INTERVAL_MINUTES, TIMEZONE
from data_pipeline.timezones import to_utc
from data_pipeline.usability import find_usable_targets, find_usable_windows

# Gaps of up to 15 minutes are filled. Speeds can change completely in a longer time.
FILL_LIMIT = 3

TRAIN_SHARE = 0.7
VALIDATION_SHARE = 0.1


class Issue(IntEnum):
    """Why a source reading was not accepted. The names are stored in Parquet."""

    none = 0
    missing = 1
    zero = 2
    out_of_range = 3
    flat = 4


class Quality(IntEnum):
    observed = 0
    filled = 1
    missing = 2


@dataclass(frozen=True)
class CleanData:
    """Arrays have one row per time in `index` and one column per sensor.

    `usable_window` marks the last input reading of each usable window.
    """

    index: pd.DatetimeIndex
    sensor_ids: list[str]
    source: np.ndarray
    speed: np.ndarray
    issue: np.ndarray
    quality: np.ndarray
    duplicated: np.ndarray
    usable_target: np.ndarray
    usable_window: np.ndarray
    copied_days: pd.DataFrame
    partial_copies: pd.DataFrame


def classify(values: np.ndarray, hours: np.ndarray, rules: Rules) -> np.ndarray:
    issue = np.full(values.shape, Issue.none, dtype=np.int8)
    issue[detection.find_flat(values, hours, rules)] = Issue.flat
    issue[detection.find_out_of_range(values)] = Issue.out_of_range
    issue[values == 0] = Issue.zero
    issue[np.isnan(values)] = Issue.missing
    return issue


def fill_short_gaps(values: np.ndarray, issue: np.ndarray) -> np.ndarray:
    """Carry the last accepted reading into gaps of at most FILL_LIMIT readings.

    Longer gaps stay empty from their first reading on. Gaps with a flat reading also
    stay empty, because filling them would bring the stuck value back.
    """
    filled = values.copy()
    for column in range(values.shape[1]):
        invalid = issue[:, column] != Issue.none
        edges = np.flatnonzero(np.diff(np.concatenate(([0], invalid, [0]))))
        for start, end in zip(edges[::2], edges[1::2], strict=True):
            is_short = end - start <= FILL_LIMIT
            is_flat = (issue[start:end, column] == Issue.flat).any()
            if start > 0 and is_short and not is_flat:
                filled[start:end, column] = values[start - 1, column]
    return filled


def get_local_hours(index: pd.DatetimeIndex) -> np.ndarray:
    return index.tz_convert(TIMEZONE).hour.to_numpy()


def clean(speeds: pd.DataFrame, rules: Rules) -> CleanData:
    ordered = speeds.sort_index()
    ordered.index = to_utc(pd.DatetimeIndex(ordered.index))
    sensor_ids = [str(sensor) for sensor in speeds.columns]
    # Absent times become rows of missing readings.
    index = pd.date_range(
        ordered.index[0],
        ordered.index[-1],
        freq=f"{INTERVAL_MINUTES}min",
        name="time_utc",
    )
    source = ordered.reindex(index).to_numpy()
    local = index.tz_convert(TIMEZONE).tz_localize(None)
    copied_days, partial_copies = detection.find_copied_days(source, local, sensor_ids)
    duplicated = detection.mark_copied_days(copied_days, local, sensor_ids)
    issue = classify(source, get_local_hours(index), rules)
    accepted = np.where(issue == Issue.none, source, np.nan)
    speed = fill_short_gaps(accepted, issue)

    quality = np.full(source.shape, Quality.observed, dtype=np.int8)
    quality[issue != Issue.none] = Quality.filled
    quality[np.isnan(speed)] = Quality.missing
    targets = find_usable_targets(quality == Quality.observed, duplicated)
    return CleanData(
        index=index,
        sensor_ids=sensor_ids,
        source=source,
        speed=speed,
        issue=issue,
        quality=quality,
        duplicated=duplicated,
        usable_target=targets,
        usable_window=find_usable_windows(
            targets, duplicated, list(get_split_bounds(len(index)).values()), rules
        ),
        copied_days=copied_days,
        partial_copies=partial_copies,
    )


def get_split_bounds(times: int) -> dict[str, tuple[int, int]]:
    """Return the first row and the row after the last one of each period."""
    # round() keeps floating-point error from moving a boundary by one reading.
    train_end = int(round(times * TRAIN_SHARE, 6))
    validation_end = int(round(times * (TRAIN_SHARE + VALIDATION_SHARE), 6))
    return {
        "train": (0, train_end),
        "validation": (train_end, validation_end),
        "test": (validation_end, times),
    }


def split(index: pd.DatetimeIndex) -> dict[str, dict[str, str | int]]:
    """Return consecutive training, validation and test periods in time order."""
    return {
        name: {
            "start_utc": index[start].isoformat(),
            "end_utc": index[end - 1].isoformat(),
            "readings_per_sensor": end - start,
        }
        for name, (start, end) in get_split_bounds(len(index)).items()
    }
