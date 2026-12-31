"""Measures forecasts. All errors are forecast minus actual speed, in km/h."""

from typing import Any

import numpy as np

from data_pipeline.dataset import KMH_PER_MPH
from data_pipeline.levels import CONGESTED_RATIO

PEAK_HOURS = ((7, 10), (15, 19))
RESAMPLES = 10_000
CONFIDENCE = 0.95
SPEED_LIMITS = (0, 40, 60, 80, 90, 100, 110, 161)


def summarise(actual: np.ndarray, forecast: np.ndarray) -> dict[str, float]:
    if not len(actual):
        return {"windows": 0}
    error = forecast.astype(np.float64) - actual
    size = np.abs(error)
    return {
        "windows": len(actual),
        "mae": float(size.mean()),
        "mae_mph": float(size.mean() / KMH_PER_MPH),
        "rmse": float(np.sqrt((error**2).mean())),
        "mape": float((size / actual).mean() * 100),
        "bias": float(error.mean()),
    }


def find_segments(
    actual: np.ndarray, free_flow: np.ndarray, hour: np.ndarray, weekday: np.ndarray
) -> dict[str, np.ndarray]:
    """Mark the groups of windows by the conditions at the target time."""
    congested = actual < CONGESTED_RATIO * free_flow
    in_peak = np.any([(hour >= start) & (hour < end) for start, end in PEAK_HOURS], axis=0)
    return {
        "all": np.ones(len(actual), dtype=bool),
        "congested": congested,
        "not_congested": ~congested,
        "weekday_peak": in_peak & (weekday < 5),
    }


def compare(
    actual: np.ndarray, model: np.ndarray, baseline: np.ndarray, days: np.ndarray
) -> dict[str, Any]:
    """Return how much lower the mean absolute error of the model is, in percent.

    The interval resamples whole days, because errors of one day are related.
    """
    _, codes = np.unique(days, return_inverse=True)
    model_total, baseline_total = (
        np.bincount(codes, np.abs(forecast.astype(np.float64) - actual))
        for forecast in (model, baseline)
    )
    count = len(model_total)
    drawn = np.random.default_rng(0).integers(0, count, (RESAMPLES, count))
    ratios = model_total[drawn].sum(axis=1) / baseline_total[drawn].sum(axis=1)
    margin = 50 * (1 - CONFIDENCE)
    low, high = np.percentile(100 * (1 - ratios), (margin, 100 - margin))
    return {
        "improvement": float(100 * (1 - model_total.sum() / baseline_total.sum())),
        "interval": [float(low), float(high)],
        "days": count,
        "days_better": int((model_total < baseline_total).sum()),
    }


def summarise_groups(
    actual: np.ndarray, forecast: np.ndarray, groups: np.ndarray, count: int
) -> list[dict[str, float] | None]:
    """Return windows, bias and mean absolute error for each numbered group."""
    error = forecast.astype(np.float64) - actual
    windows = np.bincount(groups, minlength=count)
    bias = np.bincount(groups, error, count)
    size = np.bincount(groups, np.abs(error), count)
    return [
        {"windows": int(n), "bias": float(b / n), "mae": float(s / n)} if n else None
        for n, b, s in zip(windows, bias, size, strict=True)
    ]


def check_residuals(
    actual: np.ndarray, forecast: np.ndarray, hour: np.ndarray
) -> dict[str, Any]:
    limits = SPEED_LIMITS[1:-1]
    groups = len(SPEED_LIMITS) - 1
    return {
        "hour": summarise_groups(actual, forecast, hour.astype(int), 24),
        "actual_speed": summarise_groups(actual, forecast, np.digitize(actual, limits), groups),
        "forecast_speed": summarise_groups(
            actual, forecast, np.digitize(forecast, limits), groups
        ),
    }


def summarise_interval(
    actual: np.ndarray, lower: np.ndarray, upper: np.ndarray
) -> dict[str, float]:
    if not len(actual):
        return {"windows": 0}
    return {
        "windows": len(actual),
        "coverage": float(((actual >= lower) & (actual <= upper)).mean()),
        "below": float((actual < lower).mean()),
        "above": float((actual > upper).mean()),
        "mean_width": float((upper - lower).mean(dtype=np.float64)),
        "median_width": float(np.median(upper - lower)),
    }
