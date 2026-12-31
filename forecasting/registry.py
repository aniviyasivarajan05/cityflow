"""Stores the selected model as one folder and loads it for forecasting."""

import hashlib
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from data_pipeline.dataset import INTERVAL_MINUTES
from forecasting.config import (
    HIGHEST_SPEED_KMH,
    HORIZONS,
    HORIZONS_MINUTES,
    INTERVAL_LEVEL,
    MODEL_NAME,
    MODEL_VERSION,
)
from forecasting.datasets import Network, Panel, Windows, build_calendar
from forecasting.errors import ForecastingError
from forecasting.features import FEATURE_NAMES, FeatureBuilder, FeatureMatrix, Statistics
from forecasting.intervals import apply_margins, get_state
from forecasting.models import SUFFIXES, Model, to_speed
from forecasting.state import write_json

DESCRIPTION = "model.json"
STATISTICS = "statistics.npz"
PARTS = ("point", "lower", "upper")


def get_checksum(path: Path) -> str:
    with path.open("rb") as content:
        return hashlib.file_digest(content, "sha256").hexdigest()


def save_package(
    folder: Path,
    models: dict[str, dict[int, Model]],
    margins: dict[int, np.ndarray],
    network: Network,
    statistics: Statistics,
    details: dict[str, Any],
) -> None:
    """Write the models, the statistics they need and a description with checksums.

    The description is written last, so an incomplete folder cannot be loaded.
    """
    folder.mkdir(parents=True, exist_ok=True)
    (folder / DESCRIPTION).unlink(missing_ok=True)
    files = {}
    for part in PARTS:
        for minutes, horizon in zip(HORIZONS_MINUTES, HORIZONS, strict=True):
            model = models[part][horizon]
            name = f"{part}_{minutes}{SUFFIXES[model.kind]}"
            model.save(folder / name)
            files[name] = {"part": part, "horizon": horizon, "kind": model.kind}
    np.savez_compressed(
        folder / STATISTICS,
        sensor_ids=np.array(network.sensor_ids),
        lanes=network.lanes,
        upstream=network.upstream,
        downstream=network.downstream,
        free_flow=statistics.free_flow[-1],
        profile=statistics.profile[-1],
    )
    write_json(
        folder / DESCRIPTION,
        {
            "name": MODEL_NAME,
            "version": MODEL_VERSION,
            "features": list(FEATURE_NAMES),
            "horizons_minutes": list(HORIZONS_MINUTES),
            "interval_level": INTERVAL_LEVEL,
            "margins": {str(horizon): margins[horizon].tolist() for horizon in HORIZONS},
            "models": files,
            "checksums": {name: get_checksum(folder / name) for name in [*files, STATISTICS]},
            **details,
        },
    )


class Forecaster:
    """Returns forecasts and 80% intervals from recent speeds.

    Only load folders from a trusted place. Checksums reveal damaged files, but anyone who
    can replace a model can replace its checksums as well.
    """

    def __init__(self, folder: Path) -> None:
        try:
            self.details = json.loads((folder / DESCRIPTION).read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise ForecastingError(f"There is no saved model in {folder}") from None
        if self.details["features"] != list(FEATURE_NAMES):
            raise ForecastingError("The saved model was trained with other features")
        for name, checksum in self.details["checksums"].items():
            if get_checksum(folder / name) != checksum:
                raise ForecastingError(f"{name} does not match its checksum")
        self.models: dict[str, dict[int, Model]] = {part: {} for part in PARTS}
        for name, entry in self.details["models"].items():
            model = Model.load(entry["kind"], folder / name)
            self.models[entry["part"]][entry["horizon"]] = model
        self.margins = {
            int(horizon): np.array(values, dtype=np.float32)
            for horizon, values in self.details["margins"].items()
        }
        with np.load(folder / STATISTICS) as stored:
            self.network = Network(
                sensor_ids=stored["sensor_ids"].tolist(),
                lanes=stored["lanes"],
                upstream=stored["upstream"],
                downstream=stored["downstream"],
            )
            self.statistics = Statistics(stored["free_flow"][None], stored["profile"][None])

    def build_panel(self, speeds: pd.DataFrame) -> Panel:
        index = speeds.index
        step = pd.Timedelta(minutes=INTERVAL_MINUTES)
        if not isinstance(index, pd.DatetimeIndex) or index.tz is None or not len(index):
            raise ValueError("The speeds need an index of times with a time zone")
        if len(index) > 1 and not (index[1:] - index[:-1] == step).all():
            raise ValueError(f"The speeds must follow each other every {INTERVAL_MINUTES} minutes")
        unknown = set(speeds.columns) - set(self.network.sensor_ids)
        if unknown:
            raise ValueError(f"Unknown sensors: {', '.join(sorted(map(str, unknown)))}")
        values = speeds.reindex(columns=self.network.sensor_ids).to_numpy(np.float32)
        possible = (values > 0) & (values <= np.float32(HIGHEST_SPEED_KMH))
        return Panel(
            index=index.tz_convert("UTC"),
            speed=np.where(possible, values, np.float32(np.nan)),
            duplicated=np.zeros(values.shape, dtype=bool),
            network=self.network,
            calendar=build_calendar(index.tz_convert("UTC")),
            periods={},
            version="",
        )

    def list_windows(self, builder: FeatureBuilder, rows: np.ndarray) -> Windows:
        """List the sensors that can be forecast at each of the given times."""
        columns = np.arange(len(self.network.sensor_ids), dtype=np.int32)
        windows = Windows(
            np.repeat(rows.astype(np.int32), len(columns)), np.tile(columns, len(rows))
        )
        free_flow = self.statistics.free_flow[0, windows.columns]
        return windows[np.isfinite(builder.get_latest(windows)) & np.isfinite(free_flow)]

    def predict(
        self, builder: FeatureBuilder, windows: Windows
    ) -> Iterator[tuple[int, np.ndarray, np.ndarray, np.ndarray]]:
        """Yield each horizon in minutes with the speeds and their lower and upper limits."""
        matrix = FeatureMatrix(builder, windows, len(windows))
        state = get_state(matrix.latest, self.statistics.free_flow[0, windows.columns])
        for minutes, horizon in zip(HORIZONS_MINUTES, HORIZONS, strict=True):
            inputs = matrix.set_horizon(horizon)
            point, lower, upper = (
                to_speed(matrix.latest, self.models[part][horizon].predict(inputs))
                for part in PARTS
            )
            margins = self.margins[horizon]
            yield minutes, point, *apply_margins(point, lower, upper, state, margins)

    def forecast(self, speeds: pd.DataFrame) -> pd.DataFrame:
        """Forecast from the last row of a table with one column of km/h per sensor.

        Eight days of readings every five minutes supply all inputs. With fewer, the values
        of yesterday and last week are missing and forecasts are less certain. Missing,
        zero and duplicated readings must be empty. Sensors without a reading in the last
        hour or without a known free-flow speed are left out of the result.
        """
        panel = self.build_panel(speeds)
        builder = FeatureBuilder(panel, self.statistics)
        windows = self.list_windows(builder, np.array([len(panel.speed) - 1]))
        if not len(windows):
            raise ValueError("No sensor has a usable reading in the last hour")
        time = panel.index[-1]
        tables = []
        for minutes, point, lower, upper in self.predict(builder, windows):
            tables.append(
                pd.DataFrame(
                    {
                        "sensor_id": np.array(self.network.sensor_ids)[windows.columns],
                        "forecast_time": time,
                        "target_time": time + pd.Timedelta(minutes=minutes),
                        "horizon_minutes": minutes,
                        "speed_kmh": point,
                        "lower_kmh": lower,
                        "upper_kmh": upper,
                    }
                )
            )
        return pd.concat(tables, ignore_index=True)
