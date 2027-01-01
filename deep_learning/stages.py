"""The steps from the prepared readings to the stored comparison of all models."""

import hashlib
import json
import logging
import time
from collections.abc import Iterator
from dataclasses import asdict, replace
from datetime import UTC, datetime
from functools import cached_property
from pathlib import Path
from typing import Any

import numpy as np
import psutil
import torch

from data_pipeline.levels import get_levels
from deep_learning import comparison
from deep_learning.comparison import REFERENCE
from deep_learning.config import DEEP_VERSION, KINDS, Choice, DeepPaths, DeepSettings
from deep_learning.networks import count_parameters, create_network
from deep_learning.sequences import CHANNELS, Scaling, SequenceBuilder
from deep_learning.training import TrainedNetwork, train
from forecasting import levels
from forecasting.audit import scramble
from forecasting.baselines import BASELINES
from forecasting.config import HORIZONS, HORIZONS_MINUTES
from forecasting.datasets import Windows, list_training_windows, sample
from forecasting.errors import ForecastingError
from forecasting.evaluation import find_segments, summarise, summarise_interval
from forecasting.features import FeatureBuilder, FeatureMatrix, build_statistics
from forecasting.intervals import apply_margins, calibrate, get_state
from forecasting.models import MODELS
from forecasting.stages import LIMITS, Workflow, timed
from forecasting.state import read_json, remember, write_json

logger = logging.getLogger(__name__)

SEGMENTS = ("all", "congested", "weekday_peak")
BASE_MODELS = (*BASELINES, *MODELS)
TRIAL_WINDOWS = 50_000
CHECKED_TIMES = 12
SPEED_REPEATS = 30


class DeepWorkflow:
    """Uses the windows, statistics and stored forecasts of the existing models."""

    def __init__(
        self, base: Workflow, settings: DeepSettings | None = None, root: Path | None = None
    ) -> None:
        self.base = base
        self.settings = settings or DeepSettings()
        key = json.dumps([self.settings.to_dict(), base.paths.run_id, CHANNELS, DEEP_VERSION])
        paths = DeepPaths(hashlib.sha256(key.encode()).hexdigest()[:12])
        self.paths = replace(paths, root=root) if root else paths
        torch.set_num_threads(self.settings.threads)
        logger.info("Run %s, based on run %s", self.paths.run_id, base.paths.run_id)

    @cached_property
    def sequences(self) -> SequenceBuilder:
        return SequenceBuilder(self.base.builder)

    @cached_property
    def candidates(self) -> Windows:
        return list_training_windows(self.base.panel, self.base.usable, self.base.settings)

    @cached_property
    def check_windows(self) -> Windows:
        settings = self.settings
        return sample(
            self.base.list_period("validation"), settings.check_windows, settings.seeds[0]
        )

    @cached_property
    def scaling(self) -> Scaling:
        settings = self.settings

        def fit() -> dict[str, Any]:
            chosen = sample(self.candidates, settings.scaling_windows, settings.seeds[0])
            return self.sequences.fit_scaling(chosen, settings.chunk).to_dict()

        return Scaling.from_dict(remember(self.get_state_path("scaling"), fit))

    def get_state_path(self, name: str) -> Path:
        return self.paths.run / f"{name}.json"

    def read_state(self, name: str) -> Any:
        path = self.get_state_path(name)
        if not path.exists():
            raise ForecastingError(f"Run the {name} command first")
        return read_json(path)

    def sample_training(self, count: int) -> Windows:
        """Draw windows like the existing models, which gives the same ones for the same count."""
        return sample(self.candidates, count, self.base.settings.seed)

    # Training

    def trial(self) -> None:
        """Measure time and memory of short runs. Their weights are not kept."""
        windows = self.sample_training(TRIAL_WINDOWS)
        check = self.check_windows[:: max(len(self.check_windows) // 10_000, 1)]
        _ = self.scaling
        results = {}
        for kind in KINDS:
            for choice in self.settings.choices:
                folder = self.paths.run / "trial" / f"{kind}-{choice.name}"
                details = train(
                    kind, choice, 0, 1, self.sequences, windows, check,
                    self.scaling, self.settings, folder,
                )
                memory = psutil.Process().memory_info()
                peak = getattr(memory, "peak_wset", memory.rss) / 2**30
                rate = len(windows) / details["seconds"]
                results[folder.name] = {"windows_per_second": rate, "peak_gigabytes": peak}
                logger.info("%s: %.0f windows/s, peak memory %.1f GB", folder.name, rate, peak)
        write_json(self.get_state_path("trial"), results)

    def audit(self) -> None:
        """Replace everything after some forecast times and check that no input changes."""

        def check() -> dict[str, Any]:
            base = self.base
            rng = np.random.default_rng(base.settings.seed)
            compared = changed = reacting = 0
            for name in ("train", "validation"):
                windows = self.candidates if name == "train" else base.list_period(name)
                for row in rng.choice(np.unique(windows.rows), 3, replace=False):
                    chosen = windows[windows.rows == row]
                    original = self.sequences.build_raw(chosen)[0]
                    for first, expected in ((row + 1, False), (row, True)):
                        later = np.arange(first, len(base.panel.speed))
                        panel = scramble(base.panel, later, int(row))
                        builder = FeatureBuilder(panel, build_statistics(panel))
                        after = SequenceBuilder(builder).build_raw(chosen)[0]
                        same = np.isclose(original, after, rtol=0, atol=0, equal_nan=True)
                        if expected:
                            reacting += int(not same.all())
                        else:
                            compared += same.size
                            changed += int((~same).sum())
            return {
                "times": 6,
                "values_compared": compared,
                "values_changed": changed,
                "times_reacting_to_current_reading": reacting,
                "passed": changed == 0 and reacting == 6,
            }

        with timed("Leakage check"):
            result = remember(self.get_state_path("audit"), check)
        logger.info("Leakage check: %s", result)
        if not result["passed"]:
            raise ForecastingError(f"The leakage check failed: {result}")

    def tune(self) -> None:
        """Compare the same small set of settings for every kind of network."""
        settings = self.settings
        for kind in KINDS:
            def compare_choices(kind: str = kind) -> dict[str, Any]:
                windows = self.sample_training(settings.tuning_windows)
                rows = []
                for choice in settings.choices:
                    details = train(
                        kind, choice, settings.seeds[0], settings.tuning_epochs,
                        self.sequences, windows, self.check_windows, self.scaling, settings,
                        self.paths.run / "tuning" / f"{kind}-{choice.name}",
                    )
                    names = ("validation_mae", "best_epoch", "seconds", "parameters")
                    rows.append(asdict(choice) | {name: details[name] for name in names})
                best = min(rows, key=lambda row: row["validation_mae"])
                return {"choices": rows, "selected": {k: best[k] for k in asdict(choice)}}

            result = remember(self.get_state_path(f"tuning-{kind}"), compare_choices)
            logger.info("%s: %s", kind, result["selected"])

    def get_folder(self, kind: str, seed: int) -> Path:
        return self.paths.run / "models" / f"{kind}-{seed}"

    def list_runs(self) -> Iterator[tuple[str, int]]:
        return ((kind, seed) for kind in KINDS for seed in self.settings.seeds)

    def train(self) -> None:
        settings = self.settings
        windows = self.sample_training(settings.training_windows)
        # One seed of every network first, so that an early end still allows a comparison.
        for seed in settings.seeds:
            for kind in KINDS:
                choice = Choice(**self.read_state(f"tuning-{kind}")["selected"])
                with timed(f"Trained {kind} with seed {seed}"):
                    train(
                        kind, choice, seed, settings.epochs, self.sequences, windows,
                        self.check_windows, self.scaling, settings, self.get_folder(kind, seed),
                    )

    # Evaluation

    def get_prediction_path(self, period: str, kind: str, seed: int) -> Path:
        return self.paths.run / "predictions" / period / f"{kind}-{seed}.npy"

    def read_prediction(self, period: str, kind: str, seed: int) -> np.ndarray:
        return np.load(self.get_prediction_path(period, kind, seed), mmap_mode="r")

    def predict(self, period: str) -> None:
        """Apply every network to every window of a period, one part at a time."""
        folder = self.paths.run / "predictions" / period
        if (folder / "complete.json").exists():
            return
        folder.mkdir(parents=True, exist_ok=True)
        windows = self.base.list_period(period)
        models = {run: TrainedNetwork.load(self.get_folder(*run)) for run in self.list_runs()}
        outputs = {
            run: np.lib.format.open_memmap(
                self.get_prediction_path(period, *run),
                mode="w+",
                dtype=np.float32,
                shape=(len(windows), len(HORIZONS), 3),
            )
            for run in models
        }
        for start in range(0, len(windows), self.settings.chunk):
            part = slice(start, start + self.settings.chunk)
            inputs, latest = self.sequences.build(windows[part], self.scaling)
            for run, model in models.items():
                outputs[run][part] = model.apply(inputs, latest)
            if start // self.settings.chunk % 20 == 0:
                logger.info("Forecast %s of %s %s windows", start, len(windows), period)
        for output in outputs.values():
            output.flush()
        write_json(folder / "complete.json", {"windows": len(windows)})

    def check_saved(self) -> None:
        """Load every network again and repeat stored validation forecasts.

        The readings after each forecast time are replaced by random values first, so this
        also shows that the stored forecasts did not depend on them.
        """

        def check() -> dict[str, Any]:
            base = self.base
            windows = base.list_period("validation")
            rows = np.random.default_rng(1).choice(
                np.unique(windows.rows), CHECKED_TIMES, replace=False
            )
            largest, compared = 0.0, 0
            models = {run: TrainedNetwork.load(self.get_folder(*run)) for run in self.list_runs()}
            for row in rows:
                later = np.arange(row + 1, len(base.panel.speed))
                builder = FeatureBuilder(
                    scramble(base.panel, later, int(row)), base.statistics
                )
                sequences = SequenceBuilder(builder)
                chosen = np.flatnonzero(windows.rows == row)
                for run, model in models.items():
                    repeated = model.forecast(
                        sequences, windows[chosen], self.settings.chunk
                    )
                    stored = self.read_prediction("validation", *run)[chosen]
                    largest = max(largest, float(np.abs(repeated - stored).max()))
                    compared += stored.size
            return {"times": len(rows), "forecasts": compared, "difference": largest}

        result = remember(self.get_state_path("check-saved"), check)
        logger.info("%(forecasts)d repeated forecasts, difference %(difference)g", result)
        if not result["difference"] <= 1e-3:
            raise ForecastingError(f"Loaded networks forecast differently: {result}")

    def score(
        self, period: str, margins: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Score all models on all windows of a period.

        Without margins, the intervals of the networks are calibrated on this period.
        """
        base = self.base
        windows = base.list_period(period)
        free_flow = base.free_flow[windows.columns]
        state = get_state(base.builder.get_latest(windows), free_flow)
        calendar = base.panel.calendar
        first_date = calendar.date[windows.rows[0]]
        number = int((calendar.date[windows.rows[-1] + max(HORIZONS)] - first_date).astype(
            "timedelta64[D]").astype(int)) + 1
        choice = base.read_state("validate")
        given = {
            name: {m: np.array(choice["margins"][m], np.float32) for m in choice["margins"]}
            for name in [choice["selected"]]
        }
        names = [*BASE_MODELS, *KINDS]
        errors: dict[str, dict[str, np.ndarray]] = {
            segment: {name: np.zeros((len(HORIZONS), number)) for name in names}
            for segment in SEGMENTS
        }
        result: dict[str, Any] = {"runs": {}, "base": {}, "margins": {}, "levels": {}}
        matrices: dict[str, dict[str, np.ndarray]] = {}

        for position, horizon in enumerate(HORIZONS):
            minutes = str(HORIZONS_MINUTES[position])
            rows = windows.rows + horizon
            actual = base.builder.get_target(windows, horizon)
            if not np.isfinite(actual).all():
                raise ForecastingError("A scored window has no usable target")
            days = (calendar.date[rows] - first_date).astype("timedelta64[D]").astype(int)
            segments = find_segments(
                actual, free_flow, calendar.hour[rows], calendar.weekday[rows]
            )
            observed_levels = get_levels(actual, free_flow)
            matrices[minutes] = {}

            def describe(
                name: str, point: np.ndarray, limits: tuple[np.ndarray, np.ndarray] | None
            ) -> dict[str, Any]:
                if len(point) != len(actual) or not np.isfinite(point).all():
                    raise ForecastingError(f"{name} did not forecast every window")
                described = {}
                size = np.abs(point.astype(np.float64) - actual)
                share = 1 if name in BASE_MODELS else 1 / len(self.settings.seeds)
                for segment in SEGMENTS:
                    chosen = segments[segment]
                    figures = summarise(actual[chosen], point[chosen])
                    row = {key: figures[key] for key in ("windows", "mae", "rmse", "mape")}
                    if limits:
                        interval = summarise_interval(
                            actual[chosen], *(limit[chosen] for limit in limits)
                        )
                        row |= {
                            "coverage": interval["coverage"],
                            "width": interval["mean_width"],
                        }
                    described[segment] = row
                    errors[segment][name][position] += share * comparison.add_by_day(
                        size[chosen], days[chosen], number
                    )
                counts = levels.count_levels(
                    observed_levels, get_levels(point, free_flow), days, number
                )
                total = matrices[minutes].setdefault(name, np.zeros_like(counts))
                total += counts
                recall = levels.get_recall(counts.sum(axis=0))
                described["levels"] = {
                    **comparison.name_levels(recall),
                    "average": float(np.nanmean(recall)),
                }
                return described

            for name in BASE_MODELS:
                limits = None
                point = base.read_prediction(period, name, horizon)
                if name in given:
                    low, high = (base.read_prediction(period, part, horizon) for part in LIMITS)
                    limits = apply_margins(point, low, high, state, given[name][minutes])
                result["base"].setdefault(name, {})[minutes] = describe(name, point, limits)
            for kind, seed in self.list_runs():
                key = f"{kind}-{seed}"
                low, point, high = np.array(self.read_prediction(period, kind, seed)[:, position]).T
                if margins is None:
                    margin = calibrate(actual, low, high, state)
                    result["margins"].setdefault(key, {})[minutes] = margin.tolist()
                else:
                    margin = np.array(margins[key][minutes], dtype=np.float32)
                row = describe(kind, point, apply_margins(point, low, high, state, margin))
                row["all"]["coverage_before"] = summarise_interval(actual, low, high)["coverage"]
                result["runs"].setdefault(key, {})[minutes] = row
            logger.info("Scored %s min", minutes)

        result["models"] = {
            kind: comparison.combine(
                [result["runs"][f"{kind}-{seed}"] for seed in self.settings.seeds]
            )
            for kind in KINDS
        }
        result["comparison"] = {
            kind: {
                segment: {
                    "average": comparison.compare_days(
                        errors[segment][kind].sum(axis=0), errors[segment][REFERENCE].sum(axis=0)
                    ),
                    **{
                        str(minutes): comparison.compare_days(
                            errors[segment][kind][position], errors[segment][REFERENCE][position]
                        )
                        for position, minutes in enumerate(HORIZONS_MINUTES)
                    },
                }
                for segment in SEGMENTS
            }
            for kind in KINDS
        }
        result["level_differences"] = {
            kind: {
                minutes: levels.compare(*self.trim(rows[kind], rows[REFERENCE]))
                for minutes, rows in matrices.items()
            }
            for kind in KINDS
        }
        result["windows"] = len(windows)
        return result

    @staticmethod
    def trim(*counts: np.ndarray) -> tuple[np.ndarray, ...]:
        """Leave out days without any window."""
        used = counts[0].sum(axis=(1, 2)) > 0
        return tuple(part[used] for part in counts)

    def validate(self) -> None:
        """Compare the networks with the current model and decide, on validation data only."""
        with timed("Validation forecasts"):
            self.predict("validation")
        self.check_saved()

        def decide() -> dict[str, Any]:
            result = self.score("validation")
            averages = {
                kind: rows["all"]["average"] for kind, rows in result["comparison"].items()
            }
            return result | {"selected": comparison.choose(averages)}

        with timed("Validation metrics"):
            result = remember(self.get_state_path("validate"), decide)
        for kind in KINDS:
            logger.info("%s against XGBoost: %s", kind, result["comparison"][kind]["all"]["average"])
        logger.info("Model to use: %s", result["selected"])

    def test(self) -> None:
        """Score the finished networks on the test period. This is meant to happen once."""
        choice = self.read_state("validate")
        if self.get_state_path("test").exists():
            logger.info("The test period has already been evaluated")
            return
        past = read_json(self.paths.test_log) if self.paths.test_log.exists() else []
        version = self.base.panel.version
        others = [
            row for row in past
            if row["data_version"] == version and row["run_id"] != self.paths.run_id
        ]
        if others:
            raise ForecastingError(
                f"Run {others[-1]['run_id']} was already evaluated on this test period. "
                "Changes made after seeing test results bias them"
            )
        now = datetime.now(UTC).isoformat(timespec="seconds")
        entry = {
            "run_id": self.paths.run_id,
            "data_version": version,
            "selected": choice["selected"],
            "evaluated_at": now,
        }
        if not past:
            write_json(self.paths.test_log, [entry])
        with timed("Test forecasts"):
            self.predict("test")
        with timed("Test metrics"):
            remember(
                self.get_state_path("test"),
                lambda: self.score("test", choice["margins"]) | {"evaluated_at": now},
            )

    # Size and speed

    def measure(self) -> None:
        """Time one forecast of all sensors, including its inputs, for the trained models."""

        def calculate() -> dict[str, Any]:
            base, settings = self.base, self.settings
            windows = base.list_period("validation")
            counts = np.bincount(windows.rows)
            windows = windows[windows.rows == counts.argmax()]

            def take_time(forecast: Any) -> float:
                seconds = []
                for _ in range(SPEED_REPEATS + 1):
                    start = time.perf_counter()
                    forecast()
                    seconds.append(time.perf_counter() - start)
                return round(1_000 * float(np.median(seconds[1:])), 1)

            result = {}
            for name in ("lightgbm", "xgboost"):
                parts = {
                    "point": {h: base.load_model(name, h) for h in HORIZONS},
                    **{part: {h: base.load_model(part, h) for h in HORIZONS} for part in LIMITS},
                }

                def forecast(parts: dict[str, Any] = parts) -> None:
                    matrix = FeatureMatrix(base.builder, windows, len(windows))
                    for horizon in HORIZONS:
                        inputs = matrix.set_horizon(horizon)
                        for models in parts.values():
                            models[horizon].predict(inputs)

                def count(names: tuple[str, ...]) -> int:
                    return sum(
                        base.get_model_path(part, h).stat().st_size
                        for part in names
                        for h in HORIZONS
                    )

                result[name] = {
                    "bytes": count((name, *LIMITS)),
                    "parameters": None,
                    "training_seconds": sum(
                        base.get_training_seconds(part) for part in (name, *LIMITS)
                    ),
                    "forecast_milliseconds": take_time(forecast),
                }
            for kind in KINDS:
                details = [
                    read_json(self.get_folder(kind, seed) / "model.json")
                    for seed in settings.seeds
                ]
                model = TrainedNetwork.load(self.get_folder(kind, settings.seeds[0]))
                result[kind] = {
                    "bytes": details[0]["bytes"],
                    "parameters": count_parameters(
    create_network(kind, details[0]["width"])                    ),
                    "training_seconds": float(np.mean(list(map(get_training_seconds, details)))),
                    "forecast_milliseconds": take_time(
                        lambda model=model: model.forecast(
                            self.sequences, windows, settings.chunk
                        )
                    ),
                }
            return {"sensors": len(windows), "models": result}

        result = remember(self.get_state_path("measure"), calculate)
        for name, row in result["models"].items():
            logger.info("%s: %s", name, row)


def get_training_seconds(details: dict[str, Any]) -> float:
    """Use the typical epoch, because the computer may have paused during one of them."""
    seconds = [epoch["seconds"] for epoch in details["epochs"]]
    return float(np.median(seconds)) * len(seconds)


STAGES = ("audit", "tune", "train", "validate", "test", "measure")
