"""Reads stored speed forecasts from PostgreSQL. No model runs while a request is answered.

The forecasting package creates the forecasts for past times.
"""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import asyncpg

from app.core.levels import CONGESTED_RATIO, LEVELS
from app.schemas.forecasts import (
    Accuracy,
    AvailableTimes,
    ComparedHorizon,
    ComparedModel,
    DataSource,
    ErrorDifference,
    ErrorFigures,
    Factors,
    HorizonDifference,
    HorizonForecast,
    HorizonLevels,
    HorizonSummary,
    LevelAccuracy,
    ModelAccuracy,
    ModelComparison,
    ModelError,
    ModelInformation,
    ModelSize,
    NetworkDifference,
    NetworkSnapshot,
    Reading,
    SegmentAccuracy,
    SensorErrors,
    SensorForecast,
    SensorForecasts,
    SnapshotSummary,
)
from app.services.analytics import DATASET_SLUG, SensorNotFoundError, open_connection
from app.services.errors import ServiceUnavailableError

NOT_LOADED = "Forecasts have not been loaded"
READING = timedelta(minutes=5)
READINGS_PER_HOUR = 12
RECENT = timedelta(hours=3)
AFTERWARDS = timedelta(hours=2)
# The model also looks for a usable reading in the last hour only.
LATEST_READINGS = 12

# The newest load is shown if there are several model or data versions.
RUN_QUERY = """
SELECT r.*, d.title, d.label, d.region, d.time_zone, d.licence, d.licence_url, d.url
FROM traffic.forecast_runs r
JOIN traffic.data_sources d ON d.id = r.data_source_id
WHERE d.slug = $1
ORDER BY r.loaded_at DESC, r.id DESC
LIMIT 1
"""
# Jumps from one issue time to the next in the primary key instead of reading every row.
TIMES_QUERY = """
WITH RECURSIVE times AS (
    SELECT min(issued_at) AS issued_at FROM traffic.speed_forecasts WHERE run_id = $1
    UNION ALL
    SELECT (
        SELECT min(f.issued_at) FROM traffic.speed_forecasts f
        WHERE f.run_id = $1 AND f.issued_at > times.issued_at
    )
    FROM times WHERE times.issued_at IS NOT NULL
)
SELECT issued_at FROM times WHERE issued_at IS NOT NULL ORDER BY issued_at
"""
NETWORK_QUERY = """
SELECT s.id, s.external_id, s.freeway, s.direction,
    ST_Y(s.location) AS latitude, ST_X(s.location) AS longitude, n.free_flow_kmh,
    f.target_at, f.speed_kmh, f.lower_kmh, f.upper_kmh, f.observed_kmh
FROM traffic.speed_forecasts f
JOIN traffic.forecast_sensors n USING (run_id, sensor_id)
JOIN traffic.sensors s ON s.id = f.sensor_id
WHERE f.run_id = $1 AND f.issued_at = $2 AND f.horizon_minutes = $3
"""
OBSERVED_QUERY = """
SELECT sensor_id, hour_start, speeds_kmh FROM traffic.observed_speeds
WHERE run_id = $1 AND hour_start BETWEEN $2 AND $3
    AND ($4::int IS NULL OR sensor_id = $4)
"""
SENSOR_QUERY = """
SELECT s.id, s.external_id, s.freeway, s.direction, s.lanes, n.free_flow_kmh
FROM traffic.sensors s
LEFT JOIN traffic.forecast_sensors n ON n.sensor_id = s.id AND n.run_id = $2
WHERE s.data_source_id = $1 AND s.external_id = $3
"""
SENSOR_FORECASTS_QUERY = """
SELECT horizon_minutes, target_at, speed_kmh, lower_kmh, upper_kmh, observed_kmh
FROM traffic.speed_forecasts
WHERE run_id = $1 AND issued_at = $2 AND horizon_minutes = ANY($3) AND sensor_id = $4
ORDER BY horizon_minutes
"""
LEVELS_QUERY = "SELECT results FROM traffic.forecast_level_results WHERE run_id = $1"
COMPARISON_QUERY = (
    "SELECT results FROM traffic.forecast_model_comparisons WHERE run_id = $1"
)
TIME_EXISTS_QUERY = """
SELECT EXISTS (
    SELECT FROM traffic.speed_forecasts WHERE run_id = $1 AND issued_at = $2
)
"""


class TimeNotFoundError(Exception):
    """The message is returned to API clients."""


@dataclass(frozen=True)
class Run:
    id: int
    row: asyncpg.Record
    details: dict[str, Any]


@asynccontextmanager
async def open_forecasts(
    pool: asyncpg.Pool,
) -> AsyncIterator[tuple[asyncpg.Connection, Run]]:
    async with open_connection(pool, "Forecasts") as connection:
        try:
            row = await connection.fetchrow(RUN_QUERY, DATASET_SLUG)
        except (asyncpg.UndefinedTableError, asyncpg.InvalidSchemaNameError):
            row = None
        if row is None:
            raise ServiceUnavailableError(NOT_LOADED)
        yield connection, Run(row["id"], row, json.loads(row["details"]))


def show(speed: float | None) -> float | None:
    """Keep enough decimals that rounding again for display gives the right value."""
    return None if speed is None else round(speed, 4)


async def read_model(pool: asyncpg.Pool) -> ModelInformation:
    async with open_forecasts(pool) as (_, run):
        row, details = run.row, run.details
    zone = ZoneInfo(row["time_zone"])

    def get_dates(name: str) -> tuple[date, date]:
        first, last = (
            datetime.fromisoformat(time).astimezone(zone).date() for time in details[name]
        )
        return first, last

    names = ("model_type", "scope", "sensors", "features", "horizons_minutes")
    return ModelInformation(
        model_name=row["model_name"],
        model_version=row["model_version"],
        data_version=row["data_version"],
        source=DataSource(
            name=row["title"],
            label=row["label"],
            region=row["region"],
            time_zone=row["time_zone"],
            licence=row["licence"],
            licence_url=row["licence_url"],
            source_url=row["url"],
        ),
        training_period=get_dates("training_period"),
        test_period=get_dates("test_period"),
        interval_level=details["interval_level"],
        congestion_ratio=CONGESTED_RATIO,
        factors=Factors.model_validate(details["factors"]),
        # Runs stored before this field existed used SHAP values.
        factor_method=details.get("factor_method", "shap"),
        **{name: details[name] for name in names},
    )


async def read_times(pool: asyncpg.Pool) -> AvailableTimes:
    async with open_forecasts(pool) as (connection, run):
        rows = await connection.fetch(TIMES_QUERY, run.id)
    return AvailableTimes(
        time_zone=run.row["time_zone"],
        interval_minutes=run.row["issue_interval_minutes"],
        default_issued_at=run.row["default_issued_at"],
        horizons_minutes=run.details["horizons_minutes"],
        issued_at=[row["issued_at"] for row in rows],
    )


def get_hour(time: datetime) -> datetime:
    return time.replace(minute=0, second=0, microsecond=0)


async def read_observed(
    connection: asyncpg.Connection,
    run: Run,
    first: datetime,
    last: datetime,
    sensor: int | None = None,
) -> dict[int, dict[datetime, float]]:
    """Return the usable readings from `first` to `last` by sensor and time."""
    rows = await connection.fetch(
        OBSERVED_QUERY, run.id, get_hour(first), get_hour(last), sensor
    )
    readings: dict[int, dict[datetime, float]] = {}
    for row in rows:
        known = readings.setdefault(row["sensor_id"], {})
        for index, speed in enumerate(row["speeds_kmh"]):
            time = row["hour_start"] + index * READING
            if speed is not None and first <= time <= last:
                known[time] = speed
    return readings


def summarise(sensors: list[SensorForecast]) -> SnapshotSummary:
    compared = [sensor for sensor in sensors if sensor.observed_kmh is not None]
    latest = [sensor.latest_kmh for sensor in sensors if sensor.latest_kmh is not None]
    errors = [abs(sensor.speed_kmh - sensor.observed_kmh) for sensor in compared]
    return SnapshotSummary(
        average_speed_kmh=round(sum(s.speed_kmh for s in sensors) / len(sensors), 4),
        average_latest_kmh=round(sum(latest) / len(latest), 4) if latest else None,
        congested_sensors=sum(
            sensor.speed_kmh < CONGESTED_RATIO * sensor.free_flow_kmh
            for sensor in sensors
        ),
        compared_sensors=len(compared),
        observed_congested_sensors=sum(
            sensor.observed_kmh < CONGESTED_RATIO * sensor.free_flow_kmh
            for sensor in compared
        ),
        mean_absolute_error_kmh=(
            round(sum(errors) / len(errors), 4) if errors else None
        ),
    )


def describe_missing_time(time: datetime) -> str:
    return f"There are no forecasts issued at {time.astimezone(UTC).isoformat()}"


async def read_network(
    pool: asyncpg.Pool, issued_at: datetime, horizon: int, limit: int
) -> NetworkSnapshot:
    async with open_forecasts(pool) as (connection, run):
        rows = await connection.fetch(NETWORK_QUERY, run.id, issued_at, horizon)
        if not rows:
            raise TimeNotFoundError(describe_missing_time(issued_at))
        first = issued_at - (LATEST_READINGS - 1) * READING
        observed = await read_observed(connection, run, first, issued_at)
    sensors = []
    for row in rows:
        known = observed.get(row["id"], {})
        sensors.append(
            SensorForecast(
                sensor_id=row["external_id"],
                freeway=row["freeway"],
                direction=row["direction"],
                latitude=row["latitude"],
                longitude=row["longitude"],
                free_flow_kmh=show(row["free_flow_kmh"]),
                latest_kmh=show(known[max(known)]) if known else None,
                speed_kmh=show(row["speed_kmh"]),
                lower_kmh=show(row["lower_kmh"]),
                upper_kmh=show(row["upper_kmh"]),
                speed_ratio=round(row["speed_kmh"] / row["free_flow_kmh"], 6),
                observed_kmh=show(row["observed_kmh"]),
            )
        )
    sensors.sort(key=lambda sensor: (sensor.speed_ratio, sensor.sensor_id))
    return NetworkSnapshot(
        issued_at=issued_at,
        target_at=rows[0]["target_at"],
        horizon_minutes=horizon,
        time_zone=run.row["time_zone"],
        summary=summarise(sensors),
        total=len(sensors),
        sensors=sensors[:limit],
    )


async def read_sensor(
    pool: asyncpg.Pool, sensor_id: str, issued_at: datetime
) -> SensorForecasts:
    async with open_forecasts(pool) as (connection, run):
        sensor = await connection.fetchrow(
            SENSOR_QUERY, run.row["data_source_id"], run.id, sensor_id
        )
        if sensor is None:
            raise SensorNotFoundError(sensor_id)
        if not await connection.fetchval(TIME_EXISTS_QUERY, run.id, issued_at):
            raise TimeNotFoundError(describe_missing_time(issued_at))
        horizons = run.details["horizons_minutes"]
        forecasts = await connection.fetch(
            SENSOR_FORECASTS_QUERY, run.id, issued_at, horizons, sensor["id"]
        )
        start, end = issued_at - RECENT, issued_at + AFTERWARDS
        observed = await read_observed(connection, run, start, end, sensor["id"])
    known = observed.get(sensor["id"], {})

    def list_readings(first: datetime, last: datetime) -> list[Reading]:
        count = int((last - first) / READING) + 1
        times = (first + index * READING for index in range(count))
        return [Reading(time=time, speed_kmh=show(known.get(time))) for time in times]

    return SensorForecasts(
        sensor_id=sensor["external_id"],
        freeway=sensor["freeway"],
        direction=sensor["direction"],
        lanes=sensor["lanes"],
        free_flow_kmh=show(sensor["free_flow_kmh"]),
        issued_at=issued_at,
        time_zone=run.row["time_zone"],
        recent=list_readings(start, issued_at),
        forecasts=[
            HorizonForecast(
                horizon_minutes=row["horizon_minutes"],
                target_at=row["target_at"],
                speed_kmh=show(row["speed_kmh"]),
                lower_kmh=show(row["lower_kmh"]),
                upper_kmh=show(row["upper_kmh"]),
                observed_kmh=show(row["observed_kmh"]),
            )
            for row in forecasts
        ],
        afterwards=list_readings(issued_at + READING, end),
    )


def build_segment(details: dict[str, Any], segment: str) -> SegmentAccuracy:
    horizons = [str(minutes) for minutes in details["horizons_minutes"]]
    models = [
        ModelAccuracy(
            name=model["name"],
            label=model["label"],
            role=model["role"],
            horizons=[
                ModelError(
                    horizon_minutes=int(minutes),
                    windows=values["windows"],
                    mae_kmh=round(values["mae"], 4),
                    rmse_kmh=round(values["rmse"], 4),
                    mape_percent=round(values["mape"], 4),
                )
                for minutes in horizons
                if (values := model["metrics"][minutes][segment])["windows"]
            ],
        )
        for model in details["models"]
    ]
    selected = []
    for minutes in horizons:
        comparison = details["comparison"][minutes]
        interval = details["intervals"][minutes][segment]
        if not interval["windows"]:
            continue
        result = comparison[segment]
        low, high = result["interval"]
        selected.append(
            HorizonSummary(
                horizon_minutes=int(minutes),
                baseline=comparison["baseline"],
                improvement_percent=round(result["improvement"], 4),
                improvement_interval=(round(low, 4), round(high, 4)),
                coverage=round(interval["coverage"], 6),
                interval_width_kmh=round(interval["mean_width"], 4),
            )
        )
    return SegmentAccuracy(models=models, selected=selected)


async def read_accuracy(pool: asyncpg.Pool) -> Accuracy:
    async with open_forecasts(pool) as (_, run):
        details = run.details
    return Accuracy(
        model_version=run.row["model_version"],
        data_version=run.row["data_version"],
        interval_level=details["interval_level"],
        all=build_segment(details, "all"),
        congested=build_segment(details, "congested"),
        weekday_peak=build_segment(details, "weekday_peak"),
        sensor_errors=[
            SensorErrors(
                horizon_minutes=int(minutes),
                median_kmh=round(errors["50"], 4),
                highest_kmh=round(errors["100"], 4),
                highest_sensor_id=errors["worst_sensor"],
            )
            for minutes, errors in details["sensor_errors"].items()
        ],
    )


async def read_levels(pool: asyncpg.Pool) -> LevelAccuracy:
    async with open_forecasts(pool) as (connection, run):
        try:
            stored = await connection.fetchval(LEVELS_QUERY, run.id)
        except asyncpg.UndefinedTableError:
            stored = None
    if stored is None:
        raise ServiceUnavailableError("The results by congestion level have not been loaded")
    results = json.loads(stored)
    return LevelAccuracy(
        model_version=run.row["model_version"],
        data_version=run.row["data_version"],
        levels=results["levels"],
        horizons=[
            HorizonLevels(horizon_minutes=int(minutes), **values)
            for minutes, values in results["horizons"].items()
        ],
    )


def build_compared_model(model: dict[str, Any], in_use: str) -> ComparedModel:
    """`in_use` is the label of the model that made the stored forecasts."""

    def get_figures(row: dict[str, Any]) -> ErrorFigures:
        return ErrorFigures(
            windows=row["windows"],
            mae_kmh=row["mae"],
            mae_spread_kmh=row.get("mae_spread"),
            rmse_kmh=row["rmse"],
            rmse_spread_kmh=row.get("rmse_spread"),
            coverage=row.get("coverage"),
        )

    size = model["size"]
    return ComparedModel(
        name=model["name"],
        label=model["label"],
        family=model["family"],
        in_use=model["label"] == in_use,
        training_runs=model["training_runs"],
        validation_mae_kmh=model["validation_mae"],
        validation_mae_spread_kmh=model["validation_mae_spread"],
        horizons=[
            ComparedHorizon(
                horizon_minutes=int(minutes),
                all=get_figures(row["all"]),
                congested=get_figures(row["congested"]),
                recall={level["key"]: row["levels"][level["key"]] for level in LEVELS},
                average_recall=row["levels"]["average"],
            )
            for minutes, row in model["horizons"].items()
        ],
        size=size
        and ModelSize(
            parameters=size["parameters"],
            megabytes=round(size["bytes"] / 1e6, 2),
            training_minutes=round(size["training_seconds"] / 60, 1),
            forecast_milliseconds=size["forecast_milliseconds"],
        ),
    )


def build_difference(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "improvement_percent": row["improvement"],
        "interval": row["interval"],
        "verdict": row["verdict"],
    }


async def read_comparison(pool: asyncpg.Pool) -> ModelComparison:
    async with open_forecasts(pool) as (connection, run):
        try:
            stored = await connection.fetchval(COMPARISON_QUERY, run.id)
        except asyncpg.UndefinedTableError:
            stored = None
    if stored is None:
        raise ServiceUnavailableError("The comparison of all models has not been loaded")
    results = json.loads(stored)
    in_use = run.details["model_type"]
    labels = {model["name"]: model["label"] for model in results["models"]}
    return ModelComparison(
        data_version=results["data_version"],
        comparison_version=results["run_id"],
        in_use=in_use,
        reference=labels[results["reference"]],
        chosen=labels[results["chosen"]],
        validation_windows=results["windows"]["validation"],
        test_windows=results["windows"]["test"],
        models=[
            build_compared_model(model, in_use) for model in results["models"]
        ],
        differences=[
            NetworkDifference(
                name=name,
                validation=ErrorDifference(
                    **build_difference(periods["validation"]["all"]["average"])
                ),
                test=ErrorDifference(
                    **build_difference(periods["test"]["all"]["average"])
                ),
                horizons=[
                    HorizonDifference(
                        horizon_minutes=int(minutes), **build_difference(row)
                    )
                    for minutes, row in periods["test"]["all"].items()
                    if minutes != "average"
                ],
            )
            for name, periods in results["comparison"].items()
        ],
    )
