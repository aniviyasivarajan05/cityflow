"""The steps from the cleaned readings to a tested and packaged model."""

import hashlib
import json
import logging
import shutil
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from functools import cached_property
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import psutil

from data_pipeline.config import Paths
from forecasting import audit, evaluation, reporting
from forecasting.baselines import BASELINES, predict_baselines
from forecasting.config import (
    HORIZONS,
    HORIZONS_MINUTES,
    MODEL_VERSION,
    QUANTILES,
    ForecastPaths,
    Settings,
)
from forecasting.datasets import (
    PERIODS,
    Panel,
    Windows,
    build_folds,
    find_windows,
    list_training_windows,
    list_windows,
    load_panel,
    sample,
)
from forecasting.errors import ForecastingError
from forecasting.explainability import explain
from forecasting.features import FEATURE_NAMES, FeatureBuilder, FeatureMatrix, build_statistics
from forecasting.intervals import STATES, apply_margins, calibrate, get_state
from forecasting.models import (
    BOOSTED,
    FIT,
    FOREST,
    MODELS,
    SUFFIXES,
    Model,
    Tuner,
    fit_forest,
    fit_lightgbm,
    fit_ridge,
    to_speed,
)
from forecasting.registry import DESCRIPTION, PARTS, Forecaster, save_package
from forecasting.state import read_json, remember, write_json
from forecasting.tracking import Tracker

logger = logging.getLogger(__name__)

SENSOR_METRICS = "sensor-metrics.csv"
LIMITS = dict(zip(("lower", "upper"), QUANTILES, strict=True))
MINUTES = dict(zip(HORIZONS, HORIZONS_MINUTES, strict=True))
RELOAD_TIMES = 24
RELOAD_HISTORY = 9 * 288


@contextmanager
def timed(message: str) -> Iterator[dict[str, float]]:
    start = time.perf_counter()
    result: dict[str, float] = {}
    yield result
    result["seconds"] = round(time.perf_counter() - start, 1)
    memory = psutil.Process().memory_info()
    peak = getattr(memory, "peak_wset", memory.rss) / 2**30
    logger.info("%s: %.0f s, peak memory %.1f GB", message, result["seconds"], peak)


class Workflow:
    def __init__(
        self,
        settings: Settings | None = None,
        root: Path | None = None,
        source: Callable[[], Panel] | None = None,
    ) -> None:
        self.settings = settings or Settings()
        self.panel = (source or (lambda: load_panel(Paths())))()
        key = json.dumps(
            [self.settings.to_dict(), self.panel.version, FEATURE_NAMES, MODEL_VERSION]
        )
        run_id = hashlib.sha256(key.encode()).hexdigest()[:12]
        paths = ForecastPaths(root) if root else ForecastPaths()
        self.paths = replace(paths, run_id=run_id)
        logger.info("Run %s, data version %s", run_id, self.panel.version)

    @cached_property
    def statistics(self):
        return build_statistics(self.panel)

    @cached_property
    def builder(self) -> FeatureBuilder:
        return FeatureBuilder(self.panel, self.statistics)

    @cached_property
    def usable(self) -> np.ndarray:
        return find_windows(self.panel, self.free_flow)

    @cached_property
    def tracker(self) -> Tracker:
        tags = {"data_version": self.panel.version, "model_version": MODEL_VERSION}
        return Tracker(self.paths, tags)

    @property
    def free_flow(self) -> np.ndarray:
        return self.statistics.free_flow[-1]

    def list_period(self, name: str) -> Windows:
        return list_windows(self.usable, *self.panel.periods[name])

    def get_state_path(self, name: str) -> Path:
        return self.paths.run / f"{name}.json"

    def read_state(self, name: str) -> Any:
        path = self.get_state_path(name)
        if not path.exists():
            raise ForecastingError(f"Run the {name} command first")
        return read_json(path)

    # Preparation

    def prepare(self) -> None:
        def count() -> dict[str, Any]:
            training = list_training_windows(self.panel, self.usable, self.settings)
            return {
                "data_version": self.panel.version,
                "settings": self.settings.to_dict(),
                "sensors": len(self.panel.network.sensor_ids),
                "sensors_forecast": int(self.usable.any(axis=0).sum()),
                "possible_windows": {
                    name: (end - start) * self.panel.speed.shape[1]
                    for name, (start, end) in self.panel.periods.items()
                },
                "windows": {name: len(self.list_period(name)) for name in PERIODS},
                "training_candidates": len(training),
                "periods": {
                    name: [str(self.panel.index[row]) for row in (start, end - 1)]
                    for name, (start, end) in self.panel.periods.items()
                },
            }

        for name, value in remember(self.get_state_path("prepare"), count).items():
            logger.info("%s: %s", name, value)

    def audit(self) -> None:
        checks = {
            "future": lambda: audit.check_future(self.panel, self.usable, self.settings),
            "statistics": lambda: audit.check_statistics(self.panel),
            "shuffled_target": lambda: audit.check_shuffled_target(
                self.builder,
                list_training_windows(self.panel, self.usable, self.settings),
                self.list_period("validation"),
                self.settings,
            ),
        }
        for name, check in checks.items():
            with timed(f"Leakage check {name}"):
                result = remember(self.get_state_path(f"audit-{name}"), check)
            logger.info("%s: %s", name, "passed" if result["passed"] else "FAILED")
            if not result["passed"]:
                raise ForecastingError(f"The leakage check {name} failed: {result}")

    # Training

    def tune(self) -> None:
        names = ["ridge", *BOOSTED, "quantiles"]
        if all(self.get_state_path(f"tuning-{name}").exists() for name in names):
            logger.info("Tuning is complete")
            return
        self.paths.run.mkdir(parents=True, exist_ok=True)
        folds = build_folds(self.panel, self.usable, self.settings)
        tuner = Tuner(self.builder, folds, self.settings)
        with timed("Ridge tuning"):
            remember(self.get_state_path("tuning-ridge"), tuner.tune_ridge)
        storage = f"sqlite:///{(self.paths.run / 'optuna.db').as_posix()}"
        for kind in BOOSTED:
            with timed(f"{kind} tuning"):
                remember(
                    self.get_state_path(f"tuning-{kind}"),
                    lambda: tuner.tune_boosting(kind, storage, kind),
                )

        def count_quantile_trees() -> dict[str, Any]:
            parameters = self.get_quantile_parameters()
            return {
                part: {
                    str(MINUTES[horizon]): tuner.count_quantile_trees(
                        horizon, quantile, parameters
                    )
                    for horizon in HORIZONS
                }
                for part, quantile in LIMITS.items()
            }

        with timed("Quantile tuning"):
            remember(self.get_state_path("tuning-quantiles"), count_quantile_trees)

    def get_quantile_parameters(self) -> dict[str, Any]:
        parameters = dict(self.read_state("tuning-lightgbm")["parameters"])
        del parameters["objective"]
        return parameters

    def get_kind(self, name: str) -> str:
        return "lightgbm" if name in LIMITS else name

    def get_model_path(self, name: str, horizon: int) -> Path:
        suffix = SUFFIXES[self.get_kind(name)]
        return self.paths.run / "models" / f"{name}_{MINUTES[horizon]}{suffix}"

    def load_model(self, name: str, horizon: int) -> Model:
        path = self.get_model_path(name, horizon)
        if not path.exists():
            raise ForecastingError("Run the train command first")
        return Model.load(self.get_kind(name), path)

    def fit(self, name: str, horizon: int, matrix: FeatureMatrix) -> Model:
        inputs, change = matrix.set_horizon(horizon), matrix.get_change(horizon)
        minutes = str(MINUTES[horizon])
        if name == "random_forest":
            return fit_forest(inputs, change, self.settings)
        if name in LIMITS:
            options = {
                **self.get_quantile_parameters(),
                "objective": "quantile",
                "alpha": LIMITS[name],
            }
            trees = self.read_state("tuning-quantiles")[name][minutes]
            return fit_lightgbm(inputs, change, options, trees, self.settings)
        tuning = self.read_state(f"tuning-{name}")
        if name == "ridge":
            # Scaling changes its input, so ridge gets a copy.
            return fit_ridge(inputs.copy(), change, tuning["parameters"]["alpha"])
        trees = tuning["trees"][minutes]
        return FIT[name](inputs, change, tuning["parameters"], trees, self.settings)

    def train(self) -> None:
        training = list_training_windows(self.panel, self.usable, self.settings)
        # The forest needs far more memory per window, so it gets a smaller sample.
        groups = (
            (("ridge", "lightgbm", "xgboost", *LIMITS), self.settings.training_windows),
            (("random_forest",), self.settings.forest_windows),
        )
        for names, count in groups:
            missing = [
                (name, horizon)
                for name in names
                for horizon in HORIZONS
                if not self.get_state_path(f"training/{name}_{MINUTES[horizon]}").exists()
            ]
            if not missing:
                continue
            windows = sample(training, count, self.settings.seed)
            with timed(f"Features of {len(windows):,} training windows"):
                matrix = FeatureMatrix(self.builder, windows, self.settings.chunk_windows)
            for name, horizon in missing:
                with timed(f"Trained {name} for {MINUTES[horizon]} minutes") as result:
                    self.fit(name, horizon, matrix).save(self.get_model_path(name, horizon))
                write_json(
                    self.get_state_path(f"training/{name}_{MINUTES[horizon]}"),
                    {**result, "windows": len(windows)},
                )
            del matrix
        logger.info("Training is complete")

    # Evaluation

    def get_prediction_path(self, period: str, name: str, horizon: int) -> Path:
        return self.paths.run / "predictions" / period / f"{name}_{MINUTES[horizon]}.npy"

    def read_prediction(self, period: str, name: str, horizon: int) -> np.ndarray:
        return np.load(self.get_prediction_path(period, name, horizon))

    def predict(self, period: str) -> None:
        """Apply every model to every window of a period, one part at a time."""
        folder = self.paths.run / "predictions" / period
        if (folder / "complete.json").exists():
            return
        windows = self.list_period(period)
        names = (*BASELINES, *MODELS, *LIMITS)
        folder.mkdir(parents=True, exist_ok=True)
        outputs = {
            (name, horizon): np.lib.format.open_memmap(
                self.get_prediction_path(period, name, horizon),
                mode="w+",
                dtype=np.float32,
                shape=(len(windows),),
            )
            for name in names
            for horizon in HORIZONS
        }
        models = {
            (name, horizon): self.load_model(name, horizon)
            for name in (*MODELS, *LIMITS)
            for horizon in HORIZONS
        }
        substitutes: dict[str, dict[str, int]] = {}
        size = self.settings.chunk_windows
        for start in range(0, len(windows), size):
            part = slice(start, start + size)
            matrix = FeatureMatrix(self.builder, windows[part], size)
            for horizon in HORIZONS:
                inputs = matrix.set_horizon(horizon)
                forecasts, replaced = predict_baselines(self.builder, matrix.windows, horizon)
                for name, forecast in forecasts.items():
                    outputs[name, horizon][part] = forecast
                    counts = substitutes.setdefault(name, {})
                    minutes = str(MINUTES[horizon])
                    counts[minutes] = counts.get(minutes, 0) + replaced[name]
                for name in (*MODELS, *LIMITS):
                    # Ridge scales its input in place.
                    given = inputs.copy() if name == "ridge" else inputs
                    change = models[name, horizon].predict(given)
                    outputs[name, horizon][part] = to_speed(matrix.latest, change)
            logger.info(
                "Forecast %s of %s %s windows",
                f"{min(start + size, len(windows)):,}",
                f"{len(windows):,}",
                period,
            )
        for output in outputs.values():
            output.flush()
        write_json(
            folder / "complete.json", {"windows": len(windows), "substitutes": substitutes}
        )

    def describe_targets(
        self, windows: Windows, horizon: int
    ) -> tuple[np.ndarray, dict[str, np.ndarray], np.ndarray, np.ndarray]:
        """Return actual speeds, segments, local hours and local days of the targets."""
        rows = windows.rows + horizon
        calendar = self.panel.calendar
        actual = self.builder.get_target(windows, horizon)
        hour = calendar.hour[rows]
        segments = evaluation.find_segments(
            actual, self.free_flow[windows.columns], hour, calendar.weekday[rows]
        )
        return actual, segments, hour, calendar.date[rows]

    def score_models(self, period: str) -> dict[str, Any]:
        """Return the metrics of every model by horizon and segment."""
        windows = self.list_period(period)
        results: dict[str, Any] = {name: {} for name in (*BASELINES, *MODELS)}
        for horizon in HORIZONS:
            actual, segments, _, _ = self.describe_targets(windows, horizon)
            if not np.isfinite(actual).all():
                raise ForecastingError("A scored window has no usable target")
            for name in results:
                forecast = self.read_prediction(period, name, horizon)
                if len(forecast) != len(actual) or not np.isfinite(forecast).all():
                    raise ForecastingError(f"{name} did not forecast every window")
                results[name][str(MINUTES[horizon])] = {
                    segment: evaluation.summarise(actual[chosen], forecast[chosen])
                    for segment, chosen in segments.items()
                }
        return results

    def validate(self) -> None:
        """Compare all models on validation data, select one and calibrate its intervals."""
        with timed("Validation forecasts"):
            self.predict("validation")

        def select() -> dict[str, Any]:
            metrics = self.score_models("validation")
            average = {
                name: float(np.mean([row["all"]["mae"] for row in rows.values()]))
                for name, rows in metrics.items()
            }
            selected = min(average, key=average.__getitem__)
            best_baseline = {
                minutes: min(BASELINES, key=lambda name: metrics[name][minutes]["all"]["mae"])
                for minutes in map(str, HORIZONS_MINUTES)
            }
            return {
                "metrics": metrics,
                "average_mae": average,
                "selected": selected,
                "best_baseline": best_baseline,
                "margins": self.calibrate(selected),
            }

        result = remember(self.get_state_path("validate"), select)
        for name, value in sorted(result["average_mae"].items(), key=lambda item: item[1]):
            logger.info("%-16s average MAE %.3f km/h", name, value)
        logger.info("Selected: %s", result["selected"])
        for name in MODELS:
            files = [self.get_model_path(name, horizon) for horizon in HORIZONS]
            self.tracker.record(
                name,
                parameters=self.describe_parameters(name),
                metrics=self.flatten("validation", result["metrics"][name])
                | {"training_seconds": self.get_training_seconds(name)},
                files=files,
            )
        for name in BASELINES:
            self.tracker.record(name, metrics=self.flatten("validation", result["metrics"][name]))

    def calibrate(self, selected: str) -> dict[str, list[float]]:
        windows = self.list_period("validation")
        state = get_state(self.builder.get_latest(windows), self.free_flow[windows.columns])
        margins = {}
        for horizon in HORIZONS:
            actual = self.builder.get_target(windows, horizon)
            point, lower, upper = (
                self.read_prediction("validation", name, horizon) for name in (selected, *LIMITS)
            )
            margins[str(MINUTES[horizon])] = calibrate(
                actual, np.minimum(lower, point), np.maximum(upper, point), state
            ).tolist()
        return margins

    def describe_parameters(self, name: str) -> dict[str, Any]:
        settings = self.settings
        if name == "random_forest":
            return {
                **FOREST,
                "training_windows": settings.forest_windows,
                "seed": settings.seed,
            }
        tuning = self.read_state(f"tuning-{name}")
        trees = {f"trees_{key}": value for key, value in tuning.get("trees", {}).items()}
        return {
            **tuning["parameters"],
            **trees,
            "training_windows": settings.training_windows,
            "seed": settings.seed,
        }

    def get_training_seconds(self, name: str) -> float:
        return sum(
            self.read_state(f"training/{name}_{minutes}")["seconds"]
            for minutes in HORIZONS_MINUTES
        )

    @staticmethod
    def flatten(period: str, rows: dict[str, Any]) -> dict[str, float]:
        return {
            f"{period}_{metric}_{segment}_{minutes}_min": values[metric]
            for minutes, segments in rows.items()
            for segment, values in segments.items()
            if values["windows"]
            for metric in ("mae", "rmse", "mape")
        }

    def test(self, allow_retest: bool = False) -> None:
        """Score the finished models on the test period. This is meant to happen once."""
        choice = self.read_state("validate")
        if self.get_state_path("test").exists():
            logger.info("The test period has already been evaluated")
            return
        past = read_json(self.paths.test_log) if self.paths.test_log.exists() else []
        same = [row for row in past if row["data_version"] == self.panel.version]
        if same and not allow_retest:
            raise ForecastingError(
                f"Run {same[-1]['run_id']} was already evaluated on this test period. Changes "
                "made after seeing test results bias them. Use --allow-retest to continue"
            )
        with timed("Test forecasts"):
            self.predict("test")
        now = datetime.now(UTC).isoformat(timespec="seconds")
        entry = {
            "run_id": self.paths.run_id,
            "data_version": self.panel.version,
            "selected": choice["selected"],
            "evaluated_at": now,
        }
        write_json(self.paths.test_log, [*past, entry])
        with timed("Test metrics"):
            result = remember(
                self.get_state_path("test"), lambda: self.evaluate(choice) | {"evaluated_at": now}
            )
        for name in (*BASELINES, *MODELS):
            self.tracker.record(name, metrics=self.flatten("test", result["metrics"][name]))

    def evaluate(self, choice: dict[str, Any]) -> dict[str, Any]:
        selected = choice["selected"]
        windows = self.list_period("test")
        free_flow = self.free_flow[windows.columns]
        state = get_state(self.builder.get_latest(windows), free_flow)
        result: dict[str, Any] = {
            "metrics": self.score_models("test"),
            "substitutes": read_json(self.paths.run / "predictions/test/complete.json")[
                "substitutes"
            ],
            "comparison": {},
            "intervals": {},
            "residuals": {},
        }
        sensors = []
        for horizon in HORIZONS:
            minutes = str(MINUTES[horizon])
            actual, segments, hour, days = self.describe_targets(windows, horizon)
            point, lower, upper, baseline = (
                self.read_prediction("test", name, horizon)
                for name in (selected, *LIMITS, choice["best_baseline"][minutes])
            )
            result["comparison"][minutes] = {
                "baseline": choice["best_baseline"][minutes],
                **{
                    name: evaluation.compare(
                        actual[chosen], point[chosen], baseline[chosen], days[chosen]
                    )
                    for name, chosen in segments.items()
                },
            }
            margins = np.array(choice["margins"][minutes], dtype=np.float32)
            raw = apply_margins(point, lower, upper, state, np.zeros_like(margins))
            low, high = apply_margins(point, lower, upper, state, margins)
            groups = segments | {
                f"now_{name}": state == number for number, name in enumerate(STATES)
            }
            result["intervals"][minutes] = {
                "before_calibration": evaluation.summarise_interval(actual, *raw),
                **{
                    name: evaluation.summarise_interval(actual[chosen], low[chosen], high[chosen])
                    for name, chosen in groups.items()
                },
            }
            result["residuals"][minutes] = evaluation.check_residuals(actual, point, hour)
            ids = self.panel.network.sensor_ids
            for column in np.unique(windows.columns):
                chosen = windows.columns == column
                sensors.append(
                    {
                        "sensor_id": ids[column],
                        "horizon_minutes": MINUTES[horizon],
                        **evaluation.summarise(actual[chosen], point[chosen]),
                        "baseline_mae": evaluation.summarise(actual[chosen], baseline[chosen])[
                            "mae"
                        ],
                    }
                )
        table = pd.DataFrame(sensors)
        table.to_csv(self.paths.run / SENSOR_METRICS, index=False, lineterminator="\n")
        result["sensors"] = {
            str(minutes): {
                "count": len(rows),
                "beating_baseline": int((rows["mae"] < rows["baseline_mae"]).sum()),
                "mae_percentiles": {
                    str(level): float(np.percentile(rows["mae"], level))
                    for level in (10, 50, 90, 100)
                },
                "worst": rows.nlargest(5, "mae")[["sensor_id", "mae", "baseline_mae"]].to_dict(
                    "records"
                ),
            }
            for minutes, rows in table.groupby("horizon_minutes")
        }
        return result

    # Output

    def explain(self) -> None:
        """Explain forecasts on validation windows, so the test period stays untouched."""
        selected = self.read_state("validate")["selected"]
        if selected not in BOOSTED:
            raise ForecastingError(f"SHAP values are not available for {selected}")

        def calculate() -> dict[str, Any]:
            windows = self.list_period("validation")
            models = {horizon: self.load_model(selected, horizon) for horizon in HORIZONS}
            free_flow = self.free_flow[windows.columns]
            limit = evaluation.CONGESTED_RATIO * free_flow
            # Congested now, or at any of the forecast times
            congested = self.builder.get_latest(windows) < limit
            for horizon in HORIZONS:
                congested |= self.builder.get_target(windows, horizon) < limit
            count, chunk = self.settings.explained_windows, self.settings.chunk_windows
            return {
                name: explain(
                    models, self.builder, sample(group, count, self.settings.seed), chunk
                )
                for name, group in (("all", windows), ("congested", windows[congested]))
            }

        with timed("SHAP values"):
            result = remember(self.get_state_path("explain"), calculate)
        for name, group in result.items():
            top = ", ".join(row["feature"] for row in group["ranking"][:5])
            logger.info("Most important features, %s: %s", name, top)

    def package(self) -> None:
        """Save the selected model and check that the loaded copy forecasts the same."""
        choice, test = self.read_state("validate"), self.read_state("test")
        selected = choice["selected"]
        if selected in BASELINES:
            raise ForecastingError("No trained model beats the baselines, so none is saved")
        names = dict(zip(PARTS, (selected, *LIMITS), strict=True))
        minutes = {str(MINUTES[horizon]): horizon for horizon in HORIZONS}
        save_package(
            self.paths.package,
            {
                part: {horizon: self.load_model(name, horizon) for horizon in HORIZONS}
                for part, name in names.items()
            },
            {
                minutes[key]: np.array(values, dtype=np.float32)
                for key, values in choice["margins"].items()
            },
            self.panel.network,
            self.statistics,
            {
                "model_type": selected,
                "run_id": self.paths.run_id,
                "data_version": self.panel.version,
                "training_period": self.read_state("prepare")["periods"]["train"],
                "parameters": self.describe_parameters(selected),
                "metrics": {
                    "validation": choice["metrics"][selected],
                    "test": test["metrics"][selected],
                    "test_intervals": test["intervals"],
                },
                "scope": "Trained on San Francisco Bay Area freeways in 2017. "
                "Not validated for Thrissur.",
            },
        )
        checked = self.check_package(selected, choice)
        write_json(self.get_state_path("package"), checked)
        logger.info("%(forecasts)d reloaded forecasts match, difference %(difference)g", checked)
        self.tracker.record(
            "package",
            parameters=self.describe_parameters(selected) | {"model_type": selected},
            metrics={
                f"test_interval_{measure}_{segment}_{key}_min": row[measure]
                for key, rows in test["intervals"].items()
                for segment, row in rows.items()
                if row["windows"]
                for measure in ("coverage", "mean_width")
            },
            files=[self.paths.package],
        )

    def check_package(self, selected: str, choice: dict[str, Any]) -> dict[str, Any]:
        """Forecast from plain history with the loaded model and compare with the test run."""
        forecaster = Forecaster(self.paths.package)
        windows = self.list_period("test")
        rows = np.random.default_rng(self.settings.seed).choice(
            np.unique(windows.rows), RELOAD_TIMES, replace=False
        )
        ids = np.array(self.panel.network.sensor_ids)
        largest, compared = 0.0, 0
        for row in rows:
            history = slice(max(row + 1 - RELOAD_HISTORY, 0), row + 1)
            forecast = forecaster.forecast(
                pd.DataFrame(
                    self.panel.speed[history], index=self.panel.index[history], columns=ids
                )
            )
            chosen = windows.rows == row
            sensors = windows.columns[chosen]
            state = get_state(
                self.builder.get_latest(windows[chosen]), self.free_flow[sensors]
            )
            for horizon in HORIZONS:
                part = forecast[forecast["horizon_minutes"] == MINUTES[horizon]]
                part = part.set_index("sensor_id").loc[ids[sensors]]
                point, lower, upper = (
                    self.read_prediction("test", name, horizon)[chosen]
                    for name in (selected, *LIMITS)
                )
                margins = np.array(choice["margins"][str(MINUTES[horizon])], dtype=np.float32)
                expected = (point, *apply_margins(point, lower, upper, state, margins))
                columns = ("speed_kmh", "lower_kmh", "upper_kmh")
                for column, values in zip(columns, expected, strict=True):
                    difference = np.abs(part[column].to_numpy() - values)
                    largest = max(largest, float(difference.max()))
                    compared += len(values)
        if not largest <= 1e-4:
            raise ForecastingError(f"Reloaded forecasts differ by up to {largest} km/h")
        return {
            "path": str(self.paths.package / DESCRIPTION),
            "times": len(rows),
            "forecasts": compared,
            "difference": largest,
        }

    def report(self) -> None:
        names = ("prepare", "validate", "test", "explain", "package")
        states = {name: self.read_state(name) for name in names}
        states["audit"] = {
            name: self.read_state(f"audit-{name}")
            for name in ("future", "statistics", "shuffled_target")
        }
        states["tuning"] = {
            name: self.read_state(f"tuning-{name}") for name in ("ridge", *BOOSTED, "quantiles")
        }
        states["training_seconds"] = {
            name: self.get_training_seconds(name) for name in (*MODELS, *LIMITS)
        }
        reporting.write_report(states, self.paths.report)
        shutil.copyfile(self.paths.run / SENSOR_METRICS, self.paths.report / SENSOR_METRICS)
        logger.info("Report written to %s", self.paths.report)
        self.tracker.record("package", files=[self.paths.report])


STAGES = (
    "prepare",
    "audit",
    "tune",
    "train",
    "validate",
    "test",
    "explain",
    "package",
    "report",
)
