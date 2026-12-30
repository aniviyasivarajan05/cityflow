"""Simple forecasts that a trained model has to beat."""

import numpy as np

from forecasting.datasets import Windows
from forecasting.features import FeatureBuilder

BASELINES = ("last_value", "last_week", "weekday_average")


def predict_baselines(
    builder: FeatureBuilder, windows: Windows, horizon: int
) -> tuple[dict[str, np.ndarray], dict[str, int]]:
    """Return the forecasts and how many of them needed a substitute.

    Every baseline has to answer every window. Without a reading last week, the average of
    this time of the week is used, and without that the latest speed.
    """
    rows = windows.rows + horizon
    latest = builder.get_latest(windows)
    profile = builder.get_profile(rows, windows.columns)
    week = builder.get_speed(builder.find_same_time(rows, 7), windows.columns)
    average = np.where(np.isfinite(profile), profile, latest)
    forecasts = {
        "last_value": latest,
        "last_week": np.where(np.isfinite(week), week, average),
        "weekday_average": average,
    }
    substitutes = {
        "last_value": 0,
        "last_week": int(np.isnan(week).sum()),
        "weekday_average": int(np.isnan(profile).sum()),
    }
    return forecasts, substitutes
