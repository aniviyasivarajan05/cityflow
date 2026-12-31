"""Describes groups of alerts in plain words, with severity, figures and a chart."""

from collections.abc import Sequence
from typing import Any

import numpy as np

from data_pipeline.levels import CONGESTED, LEVEL_KEYS, LEVELS, SEVERE

SEVERITIES = ("low", "medium", "high")
# Minutes and places from which an alert is more severe. Chosen by judgement.
LASTING_MINUTES = 30
MANY_PLACES = 3
LONG_FAULT_MINUTES, VERY_LONG_FAULT_MINUTES = 3 * 60, 24 * 60
MANY_FAULTS = 10


def rate_traffic(levels: Sequence[np.ndarray], interval_minutes: int) -> str:
    """Rate slow traffic by its levels at each place, its length and the number of places."""
    severe = max(int((part == SEVERE).sum()) for part in levels) * interval_minutes
    below = [int(((part >= 0) & (part <= CONGESTED)).sum()) for part in levels]
    congested = max(below) * interval_minutes
    places = sum(count > 0 for count in below)
    if severe >= LASTING_MINUTES or (severe and places >= MANY_PLACES):
        return "high"
    if severe or congested >= LASTING_MINUTES or places >= MANY_PLACES:
        return "medium"
    return "low"


def rate_fault(minutes: int, places: int) -> str:
    if minutes >= VERY_LONG_FAULT_MINUTES:
        return "high"
    return "medium" if minutes >= LONG_FAULT_MINUTES or places >= MANY_FAULTS else "low"


def get_worst_level(levels: Sequence[np.ndarray]) -> str | None:
    known = [int(part[part >= 0].min()) for part in levels if (part >= 0).any()]
    return LEVEL_KEYS[min(known)] if known else None


def get_level_label(key: str) -> str:
    return next(level["label"] for level in LEVELS if level["key"] == key).lower()


def tell_duration(minutes: int) -> str:
    """For example "25 minutes" or "3 hours 20 minutes"."""
    hours, rest = divmod(int(minutes), 60)
    parts = [(hours, "hour"), (rest, "minute")]
    return " ".join(f"{n} {name}{'s' if n != 1 else ''}" for n, name in parts if n) or "0 minutes"


def tell_usual(share: float) -> str:
    if share <= 0:
        return "never congested"
    return f"congested in {max(100 * share, 1):.0f}% of the readings"


def explain_drop(before: float, speed: float, normal: float, when: str) -> str:
    return (
        f"The speed fell from about {before:.0f} to {speed:.0f} km/h within 30 minutes. "
        f"At this time {when}, {normal:.0f} km/h is normal."
    )


def explain_congestion(speed: float, normal: float, share: float, when: str) -> str:
    return (
        f"Traffic was congested at {speed:.0f} km/h, where {normal:.0f} km/h is normal. "
        f"At this time {when}, the place was {tell_usual(share)} in the training period."
    )


def explain_missing(minutes: int) -> str:
    return f"No usable reading arrived for {tell_duration(minutes)}."


def explain_stuck(speed: float, minutes: int) -> str:
    return (
        f"The sensor kept reporting exactly {speed:.1f} km/h. The value had not changed for an "
        f"hour when this was noticed, and it stayed for another {tell_duration(minutes)}."
    )


def add_places(reason: str, others: int, one: str, many: str) -> str:
    if not others:
        return reason
    return f"{reason} {others} {one if others == 1 else many} as well."


def to_list(values: np.ndarray, digits: int = 1) -> list[float | None]:
    return [None if not np.isfinite(v) else round(float(v), digits) for v in values]


def build_series(**columns: Any) -> dict[str, Any]:
    """Columns of the chart. Speeds are empty where nothing is known."""
    return {
        name: to_list(values) if isinstance(values, np.ndarray) else list(values)
        for name, values in columns.items()
    }
