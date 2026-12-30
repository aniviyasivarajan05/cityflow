"""Explains the selected model with exact SHAP values for tree models."""

from typing import Any

import numpy as np

from forecasting.config import HORIZONS, HORIZONS_MINUTES
from forecasting.datasets import Windows
from forecasting.features import FEATURE_NAMES, FeatureBuilder, FeatureMatrix
from forecasting.models import Model


def explain(
    models: dict[int, Model], builder: FeatureBuilder, windows: Windows, chunk: int
) -> dict[str, Any]:
    """Return the average effect of each feature on the forecast in km/h.

    `importance` is the mean absolute SHAP value. `gap` is the largest difference between
    a forecast and the sum of its SHAP values, which has to be close to 0.
    """
    matrix = FeatureMatrix(builder, windows, chunk)
    horizons = {}
    for minutes, horizon in zip(HORIZONS_MINUTES, HORIZONS, strict=True):
        inputs = matrix.set_horizon(horizon)
        values = models[horizon].explain(inputs)
        gap = np.abs(values.sum(axis=1) - models[horizon].predict(inputs)).max()
        horizons[str(minutes)] = {
            "importance": np.abs(values[:, :-1]).mean(axis=0).tolist(),
            "gap": float(gap),
        }
    average = np.mean([row["importance"] for row in horizons.values()], axis=0)
    order = np.argsort(-average)
    return {
        "windows": len(windows),
        "ranking": [
            {"feature": FEATURE_NAMES[number], "importance": float(average[number])}
            for number in order
        ],
        "horizons": horizons,
    }
