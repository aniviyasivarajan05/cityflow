from dataclasses import dataclass
from enum import IntEnum

import numpy as np
import pandas as pd

from data_pipeline import detection
from data_pipeline.dataset import INTERVAL_MINUTES
from data_pipeline.timezones import to_utc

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
    """Arrays have one row per time in `index` and one column per sensor."""

    index: pd.DatetimeIndex
    sensor_ids: list[str]
    source: np.ndarray
    speed: np.ndarray
    issue: np.ndarray
    quality: np.ndarray
    repeated_day: np.ndarray


def classify(values: np.ndarray) -> np.ndarray:
    issue = np.full(values.shape, Issue.none, dtype=np.int8)
    issue[detection.find_flat(values)] = Issue.flat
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


def clean(speeds: pd.DataFrame) -> CleanData:
    ordered = speeds.sort_index()
    local = pd.DatetimeIndex(ordered.index)
    repeated = pd.DataFrame(
        detection.find_repeated_days(ordered.to_numpy(), local), index=to_utc(local)
    )
    ordered = ordered.set_axis(repeated.index)
    # Absent times become rows of missing readings.
    index = pd.date_range(
        ordered.index[0],
        ordered.index[-1],
        freq=f"{INTERVAL_MINUTES}min",
        name="time_utc",
    )
    source = ordered.reindex(index).to_numpy()
    issue = classify(source)
    accepted = np.where(issue == Issue.none, source, np.nan)
    speed = fill_short_gaps(accepted, issue)

    quality = np.full(source.shape, Quality.observed, dtype=np.int8)
    quality[issue != Issue.none] = Quality.filled
    quality[np.isnan(speed)] = Quality.missing
    return CleanData(
        index=index,
        sensor_ids=[str(sensor) for sensor in speeds.columns],
        source=source,
        speed=speed,
        issue=issue,
        quality=quality,
        repeated_day=repeated.reindex(index, fill_value=False).to_numpy(),
    )


def split(index: pd.DatetimeIndex) -> dict[str, dict[str, str | int]]:
    """Return consecutive training, validation and test periods in time order."""
    # round() keeps floating-point error from moving a boundary by one reading.
    train_end = int(round(len(index) * TRAIN_SHARE, 6))
    validation_end = int(round(len(index) * (TRAIN_SHARE + VALIDATION_SHARE), 6))
    bounds = {
        "train": (0, train_end),
        "validation": (train_end, validation_end),
        "test": (validation_end, len(index)),
    }
    return {
        name: {
            "start_utc": index[start].isoformat(),
            "end_utc": index[end - 1].isoformat(),
            "readings_per_sensor": end - start,
        }
        for name, (start, end) in bounds.items()
    }
