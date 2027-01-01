"""Stores forecasts of the test period in PostgreSQL, next to the speeds observed later.

The saved model repeats what it would have forecast at past times. Nothing is trained,
tuned or selected here.
"""

import json
import logging
from collections.abc import Iterator
from dataclasses import dataclass, replace
from functools import cached_property
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
from psycopg import Cursor, sql
from sqlalchemy import Engine

from data_pipeline import dataset
from data_pipeline.dataset import INTERVAL_MINUTES, READINGS_PER_HOUR, TIMEZONE
from data_pipeline.storage.postgres import copy_table, open_transaction
from forecasting.baselines import BASELINES
from forecasting.config import (
    HORIZONS_MINUTES,
    INTERVAL_LEVEL,
    LONGEST_HORIZON,
    LOOKBACK,
    ForecastPaths,
)
from forecasting.datasets import Panel, find_windows
from forecasting.errors import ForecastingError
from forecasting.evaluation import CONGESTED_RATIO
from forecasting.features import FeatureBuilder
from forecasting.registry import Forecaster
from forecasting.reporting import LABELS
from forecasting.state import read_json, write_json

logger = logging.getLogger(__name__)

# Forecasts every five minutes would need about 13 million rows. docs/forecasting.md
# compares the intervals.
ISSUE_INTERVAL_MINUTES = 30
ISSUE_INTERVAL = ISSUE_INTERVAL_MINUTES // INTERVAL_MINUTES
CHUNK_TIMES = 96
# Observed speeds are stored from this many hours before the first forecast.
HISTORY_HOURS = 3
# Measured size of a stored forecast, including its share of the index
BYTES_PER_FORECAST = 118

EVENING_HOUR = 17
EVENING_HORIZON_MINUTES = 30

SEGMENTS = ("all", "congested", "weekday_peak")
FACTORS = 8
# The inputs in plain words. "Usual" always refers to the training period.
FACTOR_LABELS = {
    "profile_change": "Usual change in speed between the issue time and the target time",
    "deviation_from_profile": "Difference between the current and the usual speed",
    "yesterday_at_target": "Speed yesterday at the target time",
    "profile_at_target": "Usual speed at the target time",
    "speed_ratio": "Current speed as a share of free flow",
    "latest_speed": "Latest usable speed",
    "last_week_at_target": "Speed a week earlier at the target time",
    "speed_0_min_ago": "Reading at the issue time",
    "speed_5_min_ago": "Reading 5 minutes before the issue time",
    "change_15": "Change in speed over the last 15 minutes",
    "mean_60": "Average speed over the last hour",
}

SAVE_RUN = """
INSERT INTO traffic.forecast_runs AS r (
    data_source_id, model_name, model_version, data_version, issue_interval_minutes,
    default_issued_at, details
)
SELECT id, %(name)s, %(version)s, %(data_version)s, %(interval)s, %(default)s, %(details)s
FROM traffic.data_sources WHERE slug = %(slug)s
ON CONFLICT (data_source_id, model_name, model_version, data_version) DO UPDATE SET
    issue_interval_minutes = excluded.issue_interval_minutes,
    default_issued_at = excluded.default_issued_at,
    details = excluded.details,
    loaded_at = now()
RETURNING id, data_source_id
"""
STORED_ACCURACY = """
SELECT f.horizon_minutes,
    count(*),
    avg(abs(f.speed_kmh::float8 - f.observed_kmh)),
    count(*) FILTER (WHERE congested),
    avg(abs(f.speed_kmh::float8 - f.observed_kmh)) FILTER (WHERE congested),
    avg((f.observed_kmh BETWEEN f.lower_kmh AND f.upper_kmh)::int)::float8
FROM traffic.speed_forecasts f
JOIN traffic.forecast_sensors s USING (run_id, sensor_id)
CROSS JOIN LATERAL (SELECT f.observed_kmh < %(ratio)s::real * s.free_flow_kmh) c (congested)
WHERE f.run_id = %(run)s AND f.evaluated
GROUP BY f.horizon_minutes
ORDER BY f.horizon_minutes
"""
STORED_SIZE = """
SELECT sum(pg_total_relation_size(name::regclass))::bigint FROM unnest(%s::text[]) AS name
"""


@dataclass(frozen=True)
class StoredTable:
    name: str
    keys: tuple[str, ...]
    values: tuple[str, ...]


SENSORS = StoredTable("forecast_sensors", ("sensor_id",), ("free_flow_kmh",))
FORECASTS = StoredTable(
    "speed_forecasts",
    ("issued_at", "horizon_minutes", "sensor_id"),
    ("target_at", "speed_kmh", "lower_kmh", "upper_kmh", "observed_kmh", "evaluated"),
)
OBSERVATIONS = StoredTable("observed_speeds", ("hour_start", "sensor_id"), ("speeds_kmh",))


def to_times(index: pd.DatetimeIndex) -> pa.Array:
    """Return UTC times without a zone. The loading transaction is set to UTC."""
    times = index.tz_convert("UTC").tz_localize(None).as_unit("s")
    return pa.array(times.to_numpy())


class Replay:
    """The issue times of the test period with everything that is stored about them."""

    def __init__(self, panel: Panel, forecaster: Forecaster) -> None:
        details = forecaster.details
        if details["data_version"] != panel.version:
            raise ForecastingError(
                f"The model was trained on data version {details['data_version']}, but the "
                f"readings have version {panel.version}"
            )
        if panel.network.sensor_ids != forecaster.network.sensor_ids:
            raise ForecastingError("The sensors differ from those of the saved model")
        self.panel, self.forecaster = panel, forecaster
        self.builder = FeatureBuilder(panel, forecaster.statistics)

    @property
    def free_flow(self) -> np.ndarray:
        return self.forecaster.statistics.free_flow[0]

    @cached_property
    def rows(self) -> np.ndarray:
        """Issue times whose last hour and last target lie in the test period."""
        start, end = self.panel.periods["test"]
        rows = np.arange(start + LOOKBACK - 1, end - LONGEST_HORIZON)
        minutes = self.panel.index[rows].minute.to_numpy()
        return rows[minutes % ISSUE_INTERVAL_MINUTES == 0]

    @cached_property
    def evaluated(self) -> np.ndarray:
        return find_windows(self.panel, self.free_flow)

    def estimate(self) -> tuple[int, float]:
        """Return the highest possible number of forecasts and their size in MB."""
        sensors = int(np.isfinite(self.free_flow).sum())
        count = len(self.rows) * sensors * len(HORIZONS_MINUTES)
        return count, count * BYTES_PER_FORECAST / 2**20

    def build_forecasts(self, sensors: np.ndarray) -> Iterator[pa.Table]:
        """Forecast one part of the issue times after the other.

        Features only look back from the issue time, so the later readings in the panel do
        not affect a forecast. They are used for the observed speeds alone.
        """
        index = self.panel.index
        for start in range(0, len(self.rows), CHUNK_TIMES):
            windows = self.forecaster.list_windows(
                self.builder, self.rows[start : start + CHUNK_TIMES]
            )
            if not len(windows):
                continue
            issued = to_times(index[windows.rows])
            evaluated = self.evaluated[windows.rows, windows.columns]
            for minutes, point, lower, upper in self.forecaster.predict(self.builder, windows):
                targets = windows.rows + minutes // INTERVAL_MINUTES
                yield pa.table(
                    {
                        "issued_at": issued,
                        "target_at": to_times(index[targets]),
                        "sensor_id": sensors[windows.columns],
                        "horizon_minutes": np.full(len(windows), minutes, dtype=np.int16),
                        "speed_kmh": point,
                        "lower_kmh": lower,
                        "upper_kmh": upper,
                        "observed_kmh": pa.array(
                            self.panel.speed[targets, windows.columns], from_pandas=True
                        ),
                        "evaluated": evaluated,
                    }
                )

    def build_sensors(self, sensors: np.ndarray) -> pa.Table:
        known = np.isfinite(self.free_flow)
        return pa.table({"sensor_id": sensors[known], "free_flow_kmh": self.free_flow[known]})

    def build_observations(self, sensors: np.ndarray) -> Iterator[pa.Table]:
        """Group the usable readings by hour. An hour without any is left out."""
        index = self.panel.index
        first = index[self.rows[0]].floor("h") - pd.Timedelta(hours=HISTORY_HOURS)
        last = index[self.rows[-1] + LONGEST_HORIZON]
        hours = pd.date_range(first, last.floor("h"), freq="h")
        start = index.get_loc(first)
        size = len(hours) * READINGS_PER_HOUR
        speed = np.full((size, self.panel.speed.shape[1]), np.nan, dtype=np.float32)
        known = self.panel.speed[start : start + size]
        speed[: len(known)] = known
        blocks = speed.reshape(len(hours), READINGS_PER_HOUR, -1).transpose(0, 2, 1)
        hour, column = np.nonzero(np.isfinite(blocks).any(axis=2) & np.isfinite(self.free_flow))
        texts = [
            "{" + ",".join("NULL" if np.isnan(value) else str(value) for value in row) + "}"
            for row in blocks[hour, column]
        ]
        yield pa.table(
            {
                "hour_start": to_times(hours[hour]),
                "sensor_id": sensors[column],
                "speeds_kmh": pa.array(texts),
            }
        )

    def choose_default(self) -> pd.Timestamp:
        """Choose the weekday 17:00 with a typical amount of expected congestion.

        Working days are ranked by the number of sensors that are expected to be congested
        30 minutes later, and the middle one is taken. The outcome plays no part in this.
        """
        calendar = self.panel.calendar
        hour, weekday = calendar.hour[self.rows], calendar.weekday[self.rows]
        chosen = (hour == EVENING_HOUR) & (weekday < 5) & ~calendar.holiday[self.rows].astype(bool)
        rows = self.rows[chosen]
        if not len(rows):
            raise ForecastingError("The test period has no weekday evening")
        windows = self.forecaster.list_windows(self.builder, rows)
        for minutes, point, _, _ in self.forecaster.predict(self.builder, windows):
            if minutes == EVENING_HORIZON_MINUTES:
                congested = point < CONGESTED_RATIO * self.free_flow[windows.columns]
        counts = np.array([congested[windows.rows == row].sum() for row in rows])
        return self.panel.index[rows[np.argsort(counts, kind="stable")[len(rows) // 2]]]


def describe_model(forecaster: Forecaster, panel: Panel, paths: ForecastPaths) -> dict[str, Any]:
    """Collect the stored evaluation results that accompany the forecasts."""
    details = forecaster.details
    run = replace(paths, run_id=details["run_id"]).run
    try:
        test, explained = (read_json(run / f"{name}.json") for name in ("test", "explain"))
    except FileNotFoundError as exc:
        raise ForecastingError(f"There are no evaluation results: {exc.filename}") from None
    selected = details["model_type"]

    def pick(rows: dict[str, Any], names: tuple[str, ...]) -> dict[str, Any]:
        return {name: rows[name] for name in names}

    def describe_factors(name: str) -> list[dict[str, Any]]:
        return [
            {
                "feature": row["feature"],
                "label": FACTOR_LABELS.get(row["feature"], row["feature"].replace("_", " ")),
                "importance_kmh": round(row["importance"], 3),
            }
            for row in explained[name]["ranking"][:FACTORS]
        ]

    start, end = panel.periods["test"]
    return {
        "model_type": LABELS[selected],
        "features": len(details["features"]),
        "interval_level": INTERVAL_LEVEL,
        "horizons_minutes": list(HORIZONS_MINUTES),
        "congestion_ratio": CONGESTED_RATIO,
        "scope": details["scope"],
        "training_period": details["training_period"],
        "test_period": [panel.index[start].isoformat(), panel.index[end - 1].isoformat()],
        "sensors": int(np.isfinite(forecaster.statistics.free_flow[0]).sum()),
        "models": [
            {
                "name": name,
                "label": LABELS[name],
                "role": (
                    "selected"
                    if name == selected
                    else "baseline" if name in BASELINES else "alternative"
                ),
                "metrics": {
                    minutes: pick(rows, SEGMENTS) for minutes, rows in test["metrics"][name].items()
                },
            }
            for name in test["metrics"]
        ],
        "comparison": {
            minutes: {"baseline": rows["baseline"], **pick(rows, SEGMENTS)}
            for minutes, rows in test["comparison"].items()
        },
        "intervals": {
            minutes: pick(rows, SEGMENTS) for minutes, rows in test["intervals"].items()
        },
        "sensor_errors": {
            minutes: {**rows["mae_percentiles"], "worst_sensor": rows["worst"][0]["sensor_id"]}
            for minutes, rows in test["sensors"].items()
        },
        "factors": {name: describe_factors(name) for name in ("all", "congested")},
        "factor_method": explained.get("method", "shap"),
        "factor_windows": explained["all"]["windows"],
    }


def sync(cursor: Cursor, table: StoredTable, parts: Iterator[pa.Table], run: int) -> dict[str, int]:
    """Make the stored rows of a run equal to the given ones."""
    target, staging = sql.Identifier("traffic", table.name), sql.Identifier(f"new_{table.name}")
    columns = (*table.keys, *table.values)

    def join(names: tuple[str, ...], pattern: str, separator: str = ", ") -> sql.Composed:
        return sql.SQL(separator).join(
            sql.SQL(pattern).format(name=sql.Identifier(name)) for name in names
        )

    cursor.execute(
        sql.SQL("CREATE TEMP TABLE {} ON COMMIT DROP AS SELECT {} FROM {} LIMIT 0").format(
            staging, join(columns, "{name}"), target
        )
    )
    rows = 0
    for part in parts:
        copy_table(cursor, f"new_{table.name}", part)
        rows += part.num_rows
    cursor.execute(sql.SQL("ANALYZE {}").format(staging))
    cursor.execute(
        sql.SQL(
            "DELETE FROM {} t WHERE run_id = %s AND NOT EXISTS (SELECT FROM {} n WHERE {})"
        ).format(target, staging, join(table.keys, "n.{name} = t.{name}", " AND ")),
        (run,),
    )
    changed = cursor.rowcount
    cursor.execute(
        sql.SQL(
            "INSERT INTO {target} AS t (run_id, {columns}) SELECT %s, {columns} FROM {staging} "
            # Rows in order of the key keep the index small.
            "ORDER BY {keys} "
            "ON CONFLICT (run_id, {keys}) DO UPDATE SET {updates} "
            "WHERE ROW({current}) IS DISTINCT FROM ROW({new})"
        ).format(
            target=target,
            staging=staging,
            columns=join(columns, "{name}"),
            keys=join(table.keys, "{name}"),
            updates=join(table.values, "{name} = excluded.{name}"),
            current=join(table.values, "t.{name}"),
            new=join(table.values, "excluded.{name}"),
        ),
        (run,),
    )
    return {"rows": rows, "changed": changed + cursor.rowcount}


def read_sensor_keys(cursor: Cursor, source: int, names: list[str]) -> np.ndarray:
    cursor.execute(
        "SELECT external_id, id FROM traffic.sensors WHERE data_source_id = %s", (source,)
    )
    keys = dict(cursor.fetchall())
    if missing := set(names) - set(keys):
        raise ForecastingError(f"{len(missing)} sensors are not in the database")
    return np.array([keys[name] for name in names], dtype=np.int32)


def check_accuracy(cursor: Cursor, run: int, details: dict[str, Any]) -> list[dict[str, Any]]:
    """Compare the errors of the stored forecasts with those of the evaluation."""
    cursor.execute(STORED_ACCURACY, {"run": run, "ratio": details["congestion_ratio"]})
    selected = next(model for model in details["models"] if model["role"] == "selected")
    result = []
    for minutes, count, mae, congested, congested_mae, coverage in cursor.fetchall():
        reported = selected["metrics"][str(minutes)]
        result.append(
            {
                "horizon_minutes": minutes,
                "windows": count,
                "mae": mae,
                "reported_mae": reported["all"]["mae"],
                "congested_windows": congested,
                "congested_mae": congested_mae,
                "reported_congested_mae": reported["congested"].get("mae"),
                "coverage": coverage,
                "reported_coverage": details["intervals"][str(minutes)]["all"]["coverage"],
            }
        )
    return result


def store(replay: Replay, details: dict[str, Any], engine: Engine | None = None) -> dict[str, Any]:
    """Write everything in one transaction. Repeating it leaves equal rows untouched."""
    saved = replay.forecaster.details
    with open_transaction(engine) as cursor:
        cursor.execute("SET LOCAL TIME ZONE 'UTC'")
        cursor.execute(
            SAVE_RUN,
            {
                "slug": dataset.SLUG,
                "name": saved["name"],
                "version": saved["version"],
                "data_version": saved["data_version"],
                "interval": ISSUE_INTERVAL_MINUTES,
                "default": replay.choose_default(),
                "details": json.dumps(details),
            },
        )
        row = cursor.fetchone()
        if row is None:
            raise ForecastingError(
                "The traffic data is not in the database. Run `python -m data_pipeline load` first"
            )
        run, source = row
        sensors = read_sensor_keys(cursor, source, replay.panel.network.sensor_ids)
        result: dict[str, Any] = {}
        for table, parts in (
            (SENSORS, iter([replay.build_sensors(sensors)])),
            (OBSERVATIONS, replay.build_observations(sensors)),
            (FORECASTS, replay.build_forecasts(sensors)),
        ):
            result[table.name] = sync(cursor, table, parts, run)
            logger.info("%s: %s", table.name, result[table.name])
        result["accuracy"] = check_accuracy(cursor, run, details)
        names = [f"traffic.{table.name}" for table in (SENSORS, OBSERVATIONS, FORECASTS)]
        cursor.execute(STORED_SIZE, (names,))
        result["megabytes"] = round(cursor.fetchone()[0] / 2**20, 1)
    return result


def run(
    panel: Panel,
    paths: ForecastPaths,
    estimate_only: bool = False,
    engine: Engine | None = None,
    forecaster: Forecaster | None = None,
) -> dict[str, Any]:
    """Replay the saved model, or another one that forecasts in the same way."""
    forecaster = forecaster or Forecaster(paths.package)
    replay = Replay(panel, forecaster)
    count, megabytes = replay.estimate()
    logger.info(
        "%s issue times every %d minutes, from %s to %s",
        f"{len(replay.rows):,}",
        ISSUE_INTERVAL_MINUTES,
        *(panel.index[replay.rows[end]].tz_convert(TIMEZONE) for end in (0, -1)),
    )
    logger.info("Estimate: at most %s forecasts, about %.0f MB", f"{count:,}", megabytes)
    if estimate_only:
        return {"forecasts": count, "megabytes": megabytes}

    result = store(replay, describe_model(forecaster, panel, paths), engine)
    logger.info("Stored size: %.0f MB", result["megabytes"])
    for row in result["accuracy"]:
        logger.info(
            "%(horizon_minutes)3d min: MAE %(mae).3f km/h stored, %(reported_mae).3f in the "
            "evaluation; coverage %(coverage).3f and %(reported_coverage).3f",
            row,
        )
    write_json(paths.report / "replay.json", result)
    return result
