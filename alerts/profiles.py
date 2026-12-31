"""Learns the normal speed of each sensor from the training period.

Medians and quantiles are used, because single incidents in the training period hardly change
them.
"""

from dataclasses import dataclass

import numpy as np

from data_pipeline.analysis import calculate_free_flow
from data_pipeline.config import Rules
from data_pipeline.dataset import READINGS_PER_DAY
from data_pipeline.levels import CONGESTED_RATIO
from forecasting.datasets import Calendar, Panel

# Types of day by weekday, Monday first. Public holidays count like Sundays.
SCHEMES: dict[str, tuple[int, ...]] = {
    "two": (0, 0, 0, 0, 0, 1, 1),
    "four": (0, 0, 0, 0, 1, 2, 3),
}
DAY_TYPE_LABELS = {
    "two": ("from Monday to Friday", "on weekends and holidays"),
    "four": ("from Monday to Thursday", "on Fridays", "on Saturdays", "on Sundays and holidays"),
}
# Readings of 10 minutes before and after are used as well, so that chance matters less.
NEIGHBOURING_STEPS = 2
MIN_READINGS = 30
# Turns the median absolute deviation into a standard deviation, for normally distributed values
MAD_TO_SD = 1.4826
# Differences below this are no more than the usual variation from one reading to the next.
LEAST_SPREAD_KMH = 3.0
UNUSUAL_QUANTILE = 0.05


def get_day_types(calendar: Calendar, scheme: str) -> np.ndarray:
    types = np.array(SCHEMES[scheme])[calendar.weekday]
    return np.where(calendar.holiday, SCHEMES[scheme][6], types)


@dataclass(frozen=True)
class Profile:
    """Tables with one entry for each type of day, five-minute step of the day and sensor."""

    scheme: str
    median: np.ndarray
    spread: np.ndarray  # Robust standard deviation in km/h
    low: np.ndarray  # Only 5% of the normal speeds are lower
    congested: np.ndarray  # Share of the readings that were congested
    free_flow: np.ndarray

    def look_up(self, name: str, calendar: Calendar, rows: slice) -> np.ndarray:
        """Return the entries for the times of the given rows."""
        table = getattr(self, name)
        types = get_day_types(calendar, self.scheme)[rows]
        return table[types, calendar.slot[rows] % READINGS_PER_DAY]


def learn_profile(panel: Panel, scheme: str) -> Profile:
    """Describe the normal speeds of the training period. Later readings are never read."""
    start, end = panel.periods["train"]
    speed = panel.speed[start:end]
    calendar = panel.calendar
    free_flow = calculate_free_flow(speed, calendar.hour[start:end], Rules()).astype(np.float32)
    types = get_day_types(calendar, scheme)[start:end]
    steps = calendar.slot[start:end] % READINGS_PER_DAY
    _, days = np.unique(calendar.date[start:end], return_inverse=True)

    sensors, kinds = speed.shape[1], max(SCHEMES[scheme]) + 1
    shape = (kinds, READINGS_PER_DAY, sensors)
    median, spread, low, congested = (np.full(shape, np.nan, np.float32) for _ in range(4))
    for kind in range(kinds):
        chosen = types == kind
        numbers, day = np.unique(days[chosen], return_inverse=True)
        table = np.full((READINGS_PER_DAY, len(numbers), sensors), np.nan, np.float32)
        table[steps[chosen], day] = speed[chosen]
        for step in range(READINGS_PER_DAY):
            around = np.arange(step - NEIGHBOURING_STEPS, step + NEIGHBOURING_STEPS + 1)
            values = table[around % READINGS_PER_DAY].reshape(-1, sensors)
            enough = np.isfinite(values).sum(axis=0) >= MIN_READINGS
            if not enough.any():
                continue
            known = np.sort(values[:, enough], axis=0)  # Missing values come last.
            count = np.isfinite(known).sum(axis=0)
            middle = pick_quantile(known, count, 0.5)
            median[kind, step, enough] = middle
            low[kind, step, enough] = pick_quantile(known, count, UNUSUAL_QUANTILE)
            distance = np.sort(np.abs(known - middle), axis=0)
            spread[kind, step, enough] = np.maximum(
                MAD_TO_SD * pick_quantile(distance, count, 0.5), LEAST_SPREAD_KMH
            )
            limit = CONGESTED_RATIO * free_flow[enough]
            congested[kind, step, enough] = (known < limit).sum(axis=0) / count
    return Profile(scheme, median, spread, low, congested, free_flow)


def pick_quantile(ordered: np.ndarray, count: np.ndarray, share: float) -> np.ndarray:
    """Quantile of each column of sorted values, of which the first `count` are known."""
    position = share * (count - 1)
    below = np.floor(position).astype(int)
    above = np.minimum(below + 1, count - 1)
    columns = np.arange(ordered.shape[1])
    part = (position - below).astype(np.float32)
    return ordered[below, columns] * (1 - part) + ordered[above, columns] * part


def measure_fit(profile: Profile, panel: Panel, period: str) -> dict[str, float]:
    """Typical distance between the speeds of a period and the normal speed."""
    rows = slice(*panel.periods[period])
    speed = panel.speed[rows]
    median = profile.look_up("median", panel.calendar, rows)
    low = profile.look_up("low", panel.calendar, rows)
    known = np.isfinite(speed) & np.isfinite(median)
    distance = np.abs(speed - median)[known]
    return {
        "median_distance_kmh": round(float(np.median(distance)), 3),
        "mean_distance_kmh": round(float(distance.mean()), 3),
        "share_below_low": round(float((speed < low)[known].mean()), 4),
    }
