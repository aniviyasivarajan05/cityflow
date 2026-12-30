"""Checks on the real data that no forecast can use information from the future."""

from typing import Any

import numpy as np

from forecasting.config import HORIZONS, HORIZONS_MINUTES, Settings
from forecasting.datasets import Panel, Windows, list_windows, sample
from forecasting.features import FeatureBuilder, FeatureMatrix, build_statistics
from forecasting.models import fit_lightgbm

AUDITED_TIMES_PER_PERIOD = 3
AUDIT_WINDOWS = 100_000
AUDIT_PARAMETERS = {"objective": "regression", "learning_rate": 0.1, "num_leaves": 63}
AUDIT_TREES = 100


def scramble(panel: Panel, rows: np.ndarray, seed: int) -> Panel:
    """Replace the speeds of the given rows with random ones, some of them missing."""
    rng = np.random.default_rng(seed)
    speed = panel.speed.copy()
    values = rng.uniform(5, 150, (len(rows), speed.shape[1])).astype(np.float32)
    values[rng.random(values.shape) < 0.2] = np.nan
    speed[rows] = values
    return panel.with_speed(speed)


def build_all(panel: Panel, windows: Windows) -> np.ndarray:
    matrix = FeatureMatrix(FeatureBuilder(panel, build_statistics(panel)), windows, len(windows))
    return np.stack([matrix.set_horizon(horizon).copy() for horizon in HORIZONS])


def check_future(panel: Panel, usable: np.ndarray, settings: Settings) -> dict[str, Any]:
    """Scramble every reading after a forecast time and rebuild all statistics and features."""
    rng = np.random.default_rng(settings.seed)
    everything = np.arange(len(panel.speed))
    compared = changed = reacting = times = 0
    for period, (start, end) in panel.periods.items():
        first = start + settings.warm_up_readings if period == "train" else start
        candidates = first + np.flatnonzero(usable[first:end].any(axis=1))
        for row in rng.choice(candidates, AUDITED_TIMES_PER_PERIOD, replace=False):
            windows = list_windows(usable, row, row + 1)
            original = build_all(panel, windows)
            after = build_all(scramble(panel, everything[row + 1 :], int(row)), windows)
            compared += original.size
            changed += int((~np.isclose(original, after, rtol=0, atol=0, equal_nan=True)).sum())
            # The check would be worthless if it could not notice a change at all.
            present = build_all(scramble(panel, everything[row : row + 1], int(row)), windows)
            reacting += int((original[:, :, 0] != present[:, :, 0]).any())
            times += 1
    return {
        "times": times,
        "values_compared": compared,
        "values_changed": changed,
        "times_reacting_to_current_reading": reacting,
        "passed": changed == 0 and reacting == times,
    }


def check_statistics(panel: Panel) -> dict[str, Any]:
    """Scramble validation and test data and rebuild the historical statistics."""
    original = build_statistics(panel)
    later = np.arange(panel.periods["train"][1], len(panel.speed))
    after = build_statistics(scramble(panel, later, 0))
    changed = sum(
        int((~np.isclose(first, second, rtol=0, atol=0, equal_nan=True)).sum())
        for first, second in (
            (original.free_flow, after.free_flow),
            (original.profile, after.profile),
        )
    )
    return {
        "values_compared": original.free_flow.size + original.profile.size,
        "values_changed": changed,
        "passed": changed == 0,
    }


def check_shuffled_target(
    builder: FeatureBuilder, train: Windows, validation: Windows, settings: Settings
) -> dict[str, Any]:
    """Train on real and on shuffled targets, and compare both with trivial forecasts.

    Skill is the reduction in mean absolute error against the latest speed. For the speed
    itself it is the share of variance explained, which is 0 for a constant forecast.
    """
    train, validation = (
        sample(windows, AUDIT_WINDOWS, settings.seed) for windows in (train, validation)
    )
    before = FeatureMatrix(builder, train, settings.chunk_windows)
    after = FeatureMatrix(builder, validation, settings.chunk_windows)
    order = np.random.default_rng(settings.seed).permutation(len(train))
    results = {}
    for minutes, horizon in zip(HORIZONS_MINUTES, HORIZONS, strict=True):
        inputs, held_out = before.set_horizon(horizon), after.set_horizon(horizon)
        change, actual = before.get_change(horizon), after.get_change(horizon)

        def forecast(target: np.ndarray) -> np.ndarray:
            model = fit_lightgbm(inputs, target, AUDIT_PARAMETERS, AUDIT_TREES, settings)
            return model.predict(held_out)

        def get_skill(prediction: np.ndarray) -> float:
            return float(1 - np.abs(prediction - actual).mean() / np.abs(actual).mean())

        speed = actual + after.latest
        shuffled_speed = forecast((change + before.latest)[order])
        results[str(minutes)] = {
            "skill": get_skill(forecast(change)),
            "skill_shuffled": get_skill(forecast(change[order])),
            "variance_explained_shuffled": float(
                1 - ((shuffled_speed - speed) ** 2).mean() / speed.var()
            ),
        }
    return {
        "horizons": results,
        "passed": all(
            row["skill"] > 0.05
            and row["skill_shuffled"] < 0.01
            and row["variance_explained_shuffled"] < 0.01
            for row in results.values()
        ),
    }
