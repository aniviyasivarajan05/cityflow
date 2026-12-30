"""Turns two quantile forecasts into calibrated 80% prediction intervals.

Calibration follows conformalized quantile regression. The correction depends on how fast
traffic moves at the forecast time, because errors are far larger in slow traffic.
"""

import numpy as np

from forecasting.config import HIGHEST_SPEED_KMH, INTERVAL_LEVEL

# Limits of the latest speed as a share of the free-flow speed
STATE_LIMITS = (0.7, 0.9)
STATES = ("congested", "slowed", "free")


def get_state(latest: np.ndarray, free_flow: np.ndarray) -> np.ndarray:
    return np.digitize(latest / free_flow, STATE_LIMITS)


def calibrate(
    actual: np.ndarray, lower: np.ndarray, upper: np.ndarray, state: np.ndarray
) -> np.ndarray:
    """Return how far to widen the interval in each state. Negative values narrow it."""
    excess = np.maximum(lower - actual, actual - upper)
    margins = np.zeros(len(STATES), dtype=np.float32)
    for number in range(len(STATES)):
        values = excess[state == number]
        if len(values):
            level = min(np.ceil((len(values) + 1) * INTERVAL_LEVEL) / len(values), 1)
            margins[number] = np.quantile(values, level, method="higher")
    return margins


def apply_margins(
    point: np.ndarray,
    lower: np.ndarray,
    upper: np.ndarray,
    state: np.ndarray,
    margins: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Correct the limits and make sure that they enclose the point forecast."""
    margin = margins[state]
    return (
        np.clip(np.minimum(lower - margin, point), 0, HIGHEST_SPEED_KMH),
        np.clip(np.maximum(upper + margin, point), 0, HIGHEST_SPEED_KMH),
    )
