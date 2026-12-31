"""Describes every reading by comparing it with the normal speed and with the last hour.

All values are known at the time of the reading: they use it and earlier ones, and the profile
of the training period.
"""

import warnings
from dataclasses import dataclass, fields

import numpy as np

from alerts.profiles import Profile
from alerts.readings import Stream
from data_pipeline.dataset import READINGS_PER_HOUR

# The latest reading is compared with the half hour before it.
BEFORE_READINGS = 6
HISTORY = READINGS_PER_HOUR
HIGHEST_SHARE = 1.2


@dataclass(frozen=True)
class Indicators:
    """One row for each time and one column for each sensor."""

    speed: np.ndarray
    normal: np.ndarray
    deviation: np.ndarray  # How far the speed is below normal, in robust standard deviations
    flow_ratio: np.ndarray  # Share of the free-flow speed
    normal_ratio: np.ndarray  # Share of the normal speed
    fall: np.ndarray  # Drop of the normal ratio against the half hour before
    change: np.ndarray  # Change of the normal ratio since the reading before
    unrest: np.ndarray  # Spread of the normal ratio in the last hour
    usual_congestion: np.ndarray  # Share of congested readings at this time of the week
    upstream: np.ndarray  # Normal ratio of the neighbours
    downstream: np.ndarray
    neighbour_fall: np.ndarray


FEATURES = tuple(
    field.name for field in fields(Indicators) if field.name not in ("speed", "normal")
)


def look_back(values: np.ndarray, first: int, last: int) -> np.ndarray:
    """Stack the values from `first` to `last` readings ago. Before the start is empty."""
    stacked = np.full((last - first + 1, *values.shape), np.nan, dtype=np.float32)
    for number, lag in enumerate(range(first, last + 1)):
        stacked[number, lag:] = values[: len(values) - lag]
    return stacked


def average_neighbours(values: np.ndarray, neighbours: np.ndarray) -> np.ndarray:
    chosen = np.where(neighbours >= 0, values[:, neighbours], np.nan)
    return np.nanmean(chosen, axis=2)


def build_indicators(
    stream: Stream, profile: Profile, start: int, end: int, speed: np.ndarray | None = None
) -> Indicators:
    """Describe the readings from `start` up to but not at `end`.

    `speed` replaces the speeds of the stream, for copies with artificial events. It has the
    rows of the whole stream.
    """
    first = max(start - HISTORY, 0)
    rows = slice(first, end)
    values = (stream.speed if speed is None else speed)[rows]
    values = np.where(stream.examined[rows], values, np.nan)
    calendar = stream.calendar
    normal = profile.look_up("median", calendar, rows)
    spread = profile.look_up("spread", calendar, rows)
    share = np.minimum(values / normal, HIGHEST_SHARE)
    with warnings.catch_warnings():
        # A median or average of missing values only is missing as well.
        warnings.simplefilter("ignore", RuntimeWarning)
        before = np.nanmedian(look_back(share, 1, BEFORE_READINGS), axis=0)
        unrest = np.nanstd(look_back(share, 0, HISTORY - 1), axis=0)
        fall = before - share
        previous = look_back(share, 1, 1)[0]
        up = average_neighbours(share, stream.network.upstream)
        down = average_neighbours(share, stream.network.downstream)
        around = np.concatenate([stream.network.upstream, stream.network.downstream], axis=1)
        neighbour_fall = average_neighbours(fall, around)
    kept = slice(start - first, None)
    return Indicators(
        **{
            name: value[kept].astype(np.float32)
            for name, value in {
                "speed": values,
                "normal": normal,
                "deviation": (normal - values) / spread,
                "flow_ratio": values / profile.free_flow,
                "normal_ratio": share,
                "fall": fall,
                "change": share - previous,
                "unrest": unrest,
                "usual_congestion": profile.look_up("congested", calendar, rows),
                "upstream": up,
                "downstream": down,
                "neighbour_fall": neighbour_fall,
            }.items()
        }
    )
