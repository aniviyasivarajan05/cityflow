"""Uses the chosen network for the Forecast Center, through the existing replay.

This is only possible if the network was clearly better than the current model on the
validation period. The forecasts of the current model stay in the database.
"""

import logging
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import Engine

from deep_learning import results
from deep_learning.comparison import REFERENCE
from deep_learning.config import NETWORK_MODEL_VERSION
from deep_learning.sequences import (
    CHANNELS,
    SCALED_CHANNELS,
    SPEED_CHANNELS,
    TIME_CHANNELS,
    SequenceBuilder,
)
from deep_learning.stages import DeepWorkflow
from deep_learning.training import DESCRIPTION, TrainedNetwork, get_checksum
from forecasting import levels, replay
from forecasting.config import HORIZONS, HORIZONS_MINUTES, INTERVAL_LEVEL, MODEL_NAME, ForecastPaths
from forecasting.datasets import Network, Windows, sample
from forecasting.errors import ForecastingError
from forecasting.evaluation import CONGESTED_RATIO, summarise
from forecasting.features import FeatureBuilder, Statistics
from forecasting.intervals import apply_margins, get_state
from forecasting.registry import STATISTICS, Forecaster
from forecasting.stages import LIMITS, MINUTES, Workflow, timed
from forecasting.state import read_json, remember, write_json

logger = logging.getLogger(__name__)

PARTS = {"lower": 0, "upper": 2}
CHECKED_TIMES = 24
CHECKED_HISTORY = 9 * 288
# Inputs that are exchanged together, in plain words
FACTORS = {
    "recent": "Speeds of the last hour",
    "usual_speed": "Usual speed until the target time",
    "yesterday": "Speeds yesterday until the target time",
    "last_week": "Speeds a week earlier until the target time",
    "time": "Time of day, weekday and holiday",
    "free_flow": "Free-flow speed of the sensor",
}


class NetworkForecaster(Forecaster):
    """Offers a saved network in the same way as the saved trees."""

    def __init__(self, folder: Path) -> None:
        self.model = TrainedNetwork.load(folder)
        self.details = read_json(folder / DESCRIPTION)
        if get_checksum(folder / STATISTICS) != self.details["statistics_checksum"]:
            raise ForecastingError(f"{STATISTICS} does not match its checksum")
        self.margins = {
            int(minutes): np.array(values, dtype=np.float32)
            for minutes, values in self.details["margins"].items()
        }
        with np.load(folder / STATISTICS) as stored:
            sensors = len(stored["sensor_ids"])
            # Networks do not look at neighbouring sensors.
            nobody = np.full((sensors, 1), -1, dtype=np.int32)
            self.network = Network(stored["sensor_ids"].tolist(), stored["lanes"], nobody, nobody)
            self.statistics = Statistics(stored["free_flow"][None], stored["profile"][None])
        self.sequences: SequenceBuilder | None = None

    def predict(
        self, builder: FeatureBuilder, windows: Windows
    ) -> Iterator[tuple[int, np.ndarray, np.ndarray, np.ndarray]]:
        if self.sequences is None or self.sequences.builder is not builder:
            self.sequences = SequenceBuilder(builder)
        forecast = self.model.forecast(self.sequences, windows, len(windows))
        state = get_state(
            builder.get_latest(windows), self.statistics.free_flow[0, windows.columns]
        )
        for position, minutes in enumerate(HORIZONS_MINUTES):
            lower, point, upper = forecast[:, position].T
            limits = apply_margins(point, lower, upper, state, self.margins[minutes])
            yield minutes, point, *limits


class ChosenWorkflow(Workflow):
    """Evaluates one training run of a network like the selected model of the base run."""

    def __init__(self, deep: DeepWorkflow) -> None:
        base = deep.base
        self.deep, self.base = deep, base
        self.settings, self.panel = base.settings, base.panel
        self.statistics, self.builder, self.usable = base.statistics, base.builder, base.usable
        validation = deep.read_state("validate")
        self.kind = validation["selected"]
        if self.kind == REFERENCE:
            raise ForecastingError(
                "No network was clearly better than the current model on validation data, so "
                "the forecasts stay as they are"
            )
        # Of the runs with different seeds, the best one on validation data is used.
        self.seed = min(
            deep.settings.seeds,
            key=lambda seed: results.average(validation["runs"][f"{self.kind}-{seed}"]),
        )
        self.margins = validation["margins"][f"{self.kind}-{self.seed}"]
        self.paths = ForecastPaths(deep.paths.root, f"{deep.paths.run_id}-chosen")

    @property
    def package_folder(self) -> Path:
        return self.base.paths.root / "models" / f"{MODEL_NAME}-{NETWORK_MODEL_VERSION}"

    def read_state(self, name: str) -> Any:
        if name == "validate":
            return self.base.read_state(name) | {"selected": self.kind, "margins": self.margins}
        return super().read_state(name)

    def read_prediction(self, period: str, name: str, horizon: int) -> np.ndarray:
        if name != self.kind and name not in PARTS:
            return self.base.read_prediction(period, name, horizon)
        stored = self.deep.read_prediction(period, self.kind, self.seed)
        return np.array(stored[:, HORIZONS.index(horizon), PARTS.get(name, 1)])

    def score_models(self, period: str) -> dict[str, Any]:
        """Add the network to the stored metrics of the other models."""
        metrics = dict(self.base.read_state("test")["metrics"])
        windows = self.list_period(period)
        metrics[self.kind] = {}
        for horizon in HORIZONS:
            actual, segments, _, _ = self.describe_targets(windows, horizon)
            forecast = self.read_prediction(period, self.kind, horizon)
            metrics[self.kind][str(MINUTES[horizon])] = {
                segment: summarise(actual[chosen], forecast[chosen])
                for segment, chosen in segments.items()
            }
        return metrics

    def evaluate(self, choice: dict[str, Any]) -> dict[str, Any]:
        complete = self.paths.run / "predictions" / "test" / "complete.json"
        source = self.base.paths.run / "predictions" / "test" / "complete.json"
        write_json(complete, read_json(source))
        return super().evaluate(choice)

    def explain(self) -> None:
        """Measure how far forecasts move when a group of inputs comes from another window."""

        def calculate() -> dict[str, Any]:
            windows = self.list_period("validation")
            limit = CONGESTED_RATIO * self.free_flow[windows.columns]
            congested = self.builder.get_latest(windows) < limit
            for horizon in HORIZONS:
                congested |= self.builder.get_target(windows, horizon) < limit
            model = TrainedNetwork.load(self.deep.get_folder(self.kind, self.seed))
            count, seed = self.settings.explained_windows, self.settings.seed
            return {
                "method": "exchange",
                **{
                    name: explain(model, self.deep.sequences, sample(group, count, seed), seed)
                    for name, group in (("all", windows), ("congested", windows[congested]))
                },
            }

        remember(self.get_state_path("explain"), calculate)

    def package(self) -> None:
        """Save the network with everything a forecast needs and check the saved copy."""
        folder = self.package_folder
        folder.mkdir(parents=True, exist_ok=True)
        (folder / DESCRIPTION).unlink(missing_ok=True)
        network = self.panel.network
        np.savez_compressed(
            folder / STATISTICS,
            sensor_ids=np.array(network.sensor_ids),
            lanes=network.lanes,
            free_flow=self.statistics.free_flow[-1],
            profile=self.statistics.profile[-1],
        )
        TrainedNetwork.load(self.deep.get_folder(self.kind, self.seed)).save(
            folder,
            {
                "name": MODEL_NAME,
                "version": NETWORK_MODEL_VERSION,
                "model_type": self.kind,
                "seed": self.seed,
                "run_id": self.paths.run_id,
                "data_version": self.panel.version,
                "features": list(CHANNELS),
                "horizons_minutes": list(HORIZONS_MINUTES),
                "interval_level": INTERVAL_LEVEL,
                "margins": self.margins,
                "statistics_checksum": get_checksum(folder / STATISTICS),
                "training_period": self.base.read_state("prepare")["periods"]["train"],
                "scope": "Trained on San Francisco Bay Area freeways in 2017. "
                "Not validated for Thrissur.",
            },
        )
        checked = self.check_package()
        write_json(self.get_state_path("package"), checked)
        logger.info("%(forecasts)d reloaded forecasts match, difference %(difference)g", checked)

    def check_package(self) -> dict[str, Any]:
        """Forecast from nine days of plain history and compare with the test forecasts."""
        forecaster = NetworkForecaster(self.package_folder)
        windows = self.list_period("test")
        rows = np.random.default_rng(self.settings.seed).choice(
            np.unique(windows.rows), CHECKED_TIMES, replace=False
        )
        ids = np.array(self.panel.network.sensor_ids)
        largest, compared = 0.0, 0
        for row in rows:
            history = slice(max(row + 1 - CHECKED_HISTORY, 0), row + 1)
            forecast = forecaster.forecast(
                pd.DataFrame(
                    self.panel.speed[history], index=self.panel.index[history], columns=ids
                )
            )
            chosen = np.flatnonzero(windows.rows == row)
            sensors = windows.columns[chosen]
            for horizon in HORIZONS:
                part = forecast[forecast["horizon_minutes"] == MINUTES[horizon]]
                part = part.set_index("sensor_id").loc[ids[sensors]]
                point = self.read_prediction("test", self.kind, horizon)[chosen]
                largest = max(largest, float(np.abs(part["speed_kmh"].to_numpy() - point).max()))
                compared += len(point)
        if not largest <= 1e-3:
            raise ForecastingError(f"Reloaded forecasts differ by up to {largest} km/h")
        return {"times": len(rows), "forecasts": compared, "difference": largest}


def explain(
    model: TrainedNetwork, sequences: SequenceBuilder, windows: Windows, seed: int
) -> dict[str, Any]:
    """Exchange one group of inputs at a time between windows drawn at random.

    The importance is the average absolute movement of the forecast in km/h. Inputs are
    related, so the values show what the network reacts to and do not add up.
    """
    raw, latest = sequences.build_raw(windows)
    other = np.random.default_rng(seed).permutation(len(windows))
    count, speeds = len(SCALED_CHANNELS), len(SPEED_CHANNELS)
    # Absolute speeds can be exchanged without changing the meaning of the others.
    absolute = raw[:, :, :speeds] + latest[:, None, None]
    free_flow = raw[:, 0, speeds + 1] + latest
    first_time = len(CHANNELS) - len(TIME_CHANNELS)

    def forecast(group: str | None) -> np.ndarray:
        values, now, limit, changed = absolute.copy(), latest, free_flow, raw.copy()
        if group == "recent":
            values[:, :, 0], now = absolute[other, :, 0], latest[other]
        elif group == "free_flow":
            limit = free_flow[other]
        elif group == "time":
            changed[:, :, first_time:] = raw[other][:, :, first_time:]
        elif group is not None:
            position = SPEED_CHANNELS.index(group)
            values[:, :, position] = absolute[other, :, position]
        changed[:, :, :speeds] = values - now[:, None, None]
        changed[:, :, speeds] = now[:, None]
        changed[:, :, speeds + 1] = (limit - now)[:, None]
        changed[:, :, count : count + speeds] = np.isfinite(values)
        scaled = (changed[:, :, :count] - model.scaling.mean) / model.scaling.spread
        changed[:, :, :count] = np.nan_to_num(scaled, nan=0)
        return model.apply(changed, now)[:, :, 1]

    usual = forecast(None)
    ranking = [
        {"feature": group, "importance": float(np.abs(forecast(group) - usual).mean())}
        for group in FACTORS
    ]
    return {
        "windows": len(windows),
        "ranking": sorted(ranking, key=lambda row: -row["importance"]),
    }


def run(deep: DeepWorkflow, engine: Engine | None = None) -> dict[str, Any]:
    """Store the forecasts of the chosen network, their results and the comparison."""
    deep.read_state("test")
    chosen = ChosenWorkflow(deep)
    with timed("Results of the chosen network"):
        remember(
            chosen.get_state_path("test"), lambda: chosen.evaluate(chosen.read_state("validate"))
        )
    with timed("Main factors"):
        chosen.explain()
    with timed("Saved model"):
        chosen.package()
    replay.FACTOR_LABELS.update(FACTORS)
    stored = replay.run(
        deep.base.panel,
        chosen.paths,
        engine=engine,
        forecaster=NetworkForecaster(chosen.package_folder),
    )
    scores = levels.evaluate(chosen)
    write_json(chosen.paths.report / "levels.json", scores)
    levels.store(scores, engine, NETWORK_MODEL_VERSION)
    results.store(deep, engine)
    logger.info("The Forecast Center now uses %s with seed %d", chosen.kind, chosen.seed)
    return stored
