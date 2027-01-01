"""Measures the networks exactly like the other models and compares errors by day.

Figures of a network are averages over its training runs, which differ only in the seed.
"""

from typing import Any

import numpy as np

from data_pipeline.levels import LEVEL_KEYS
from forecasting.evaluation import CONFIDENCE, RESAMPLES

# A new model replaces the current one only if it is better with this confidence.
REFERENCE = "xgboost"


def add_by_day(values: np.ndarray, days: np.ndarray, count: int) -> np.ndarray:
    return np.bincount(days, values, minlength=count)


def compare_days(model: np.ndarray, reference: np.ndarray) -> dict[str, Any]:
    """Return how much lower the error of the model is, in percent of the reference.

    Both arrays hold the summed absolute errors of the same windows by day. Errors of one
    day are related, so the interval resamples whole days, always the same for both.
    """
    used = reference > 0
    model, reference = model[used], reference[used]
    count = len(model)
    drawn = np.random.default_rng(0).integers(0, count, (RESAMPLES, count))
    ratios = model[drawn].sum(axis=1) / reference[drawn].sum(axis=1)
    margin = 50 * (1 - CONFIDENCE)
    low, high = np.percentile(100 * (1 - ratios), (margin, 100 - margin))
    return {
        "improvement": float(100 * (1 - model.sum() / reference.sum())),
        "interval": [float(low), float(high)],
        "days": count,
        "days_better": int((model < reference).sum()),
        "verdict": "better" if low > 0 else "worse" if high < 0 else "not_clear",
    }


def combine(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """Return mean and standard deviation of each figure over the runs of a network."""
    result: dict[str, Any] = {}
    for name, value in runs[0].items():
        values = [run[name] for run in runs]
        if isinstance(value, dict):
            result[name] = combine(values)
        elif any(entry is None for entry in values):
            result[name] = None
        elif name == "windows":
            result[name] = value
        else:
            result[name] = float(np.mean(values))
            result[f"{name}_spread"] = (
                float(np.std(values, ddof=1)) if len(values) > 1 else 0.0
            )
    return result


def choose(comparisons: dict[str, dict[str, Any]]) -> str:
    """Name the model to use. The current one stays unless another is clearly better."""
    better = {
        name: row["improvement"]
        for name, row in comparisons.items()
        if row["verdict"] == "better"
    }
    return max(better, key=better.__getitem__) if better else REFERENCE


def name_levels(values: np.ndarray) -> dict[str, float | None]:
    return {
        key: None if np.isnan(value) else float(value)
        for key, value in zip(LEVEL_KEYS, values, strict=True)
    }
