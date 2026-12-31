"""Reads traffic aggregates from PostgreSQL. The data pipeline calculates them."""

import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

import asyncpg

from app.schemas.analytics import (
    Dataset,
    DayType,
    Heatmap,
    HeatmapCell,
    HourlyProfile,
    Patterns,
    ProfileHour,
    ProfileSeries,
    Selection,
    SensorDetail,
    SensorList,
    SensorSpeed,
    SpeedBin,
    Summary,
    WorstHour,
)
from app.services.errors import ServiceUnavailableError

logger = logging.getLogger(__name__)

DATASET_SLUG = "pems-bay"
SPEED_BIN_KMH = 5
WEEKDAYS = {"all": range(1, 8), "weekday": range(1, 6), "weekend": range(6, 8)}

DATASET_QUERY = """
SELECT d.*, r.value AS method
FROM traffic.data_sources d
JOIN traffic.analysis_results r ON r.data_source_id = d.id AND r.name = 'method'
WHERE d.slug = $1
"""

# In every query below $1 is the data source or sensor, $2 and $3 are the first and last
# local date, and $4 lists the ISO weekdays.
TOTALS_QUERY = """
SELECT count(DISTINCT local_date) AS days,
    sum(total_readings) AS total,
    sum(analysed_readings) AS analysed,
    sum(congested_readings) AS congested,
    sum(speed_sum_kmh) AS speed_sum
FROM traffic.network_hours
WHERE data_source_id = $1 AND local_date BETWEEN $2 AND $3 AND iso_weekday = ANY($4)
"""
WEEKDAY_HOURS_QUERY = """
SELECT iso_weekday, local_hour,
    sum(analysed_readings) AS analysed,
    sum(congested_readings) AS congested,
    sum(speed_sum_kmh) AS speed_sum
FROM traffic.network_hours
WHERE data_source_id = $1 AND local_date BETWEEN $2 AND $3 AND iso_weekday = ANY($4)
GROUP BY iso_weekday, local_hour
"""
SPEED_BINS_QUERY = """
SELECT from_kmh, sum(readings) AS readings
FROM traffic.daily_speed_bins
WHERE data_source_id = $1 AND local_date BETWEEN $2 AND $3
    AND extract(isodow FROM local_date)::int = ANY($4)
GROUP BY from_kmh
ORDER BY from_kmh
"""
PATTERNS_QUERY = """
SELECT name, value FROM traffic.analysis_results WHERE data_source_id = $1
"""
SENSORS_QUERY = """
SELECT s.id, s.external_id, s.freeway, s.direction, s.lanes, s.free_flow_kmh,
    ST_Y(s.location) AS latitude, ST_X(s.location) AS longitude,
    coalesce(sum(d.total_readings), 0) AS total,
    coalesce(sum(d.analysed_readings), 0) AS analysed,
    coalesce(sum(d.congested_readings), 0) AS congested,
    coalesce(sum(d.speed_sum_kmh), 0) AS speed_sum
FROM traffic.sensors s
LEFT JOIN traffic.daily_sensor_speeds d ON d.sensor_id = s.id
    AND d.local_date BETWEEN $2 AND $3
    AND extract(isodow FROM d.local_date)::int = ANY($4)
WHERE s.data_source_id = $1 AND ($5::text IS NULL OR s.external_id = $5)
GROUP BY s.id
"""
SENSOR_HOURS_QUERY = """
SELECT extract(isodow FROM local_time)::int AS iso_weekday,
    extract(hour FROM local_time)::int AS local_hour,
    sum(analysed_readings) AS analysed,
    sum(congested_readings) AS congested,
    sum(mean_speed_kmh * analysed_readings) AS speed_sum
FROM (
    SELECT *, hour_start AT TIME ZONE $5 AS local_time
    FROM traffic.hourly_speeds WHERE sensor_id = $1
) h
WHERE local_time::date BETWEEN $2 AND $3
    AND extract(isodow FROM local_time)::int = ANY($4)
GROUP BY 1, 2
"""


class SensorNotFoundError(Exception):
    pass


class NoDataForDatesError(Exception):
    """The message is returned to API clients."""


@dataclass(frozen=True)
class Filters:
    """Dates outside the dataset are limited to it. None selects its first or last day."""

    start_date: date | None
    end_date: date | None
    day_type: DayType


@dataclass
class Total:
    """Adds up readings, so that averages weigh every reading equally."""

    analysed: int = 0
    congested: int = 0
    speed_sum: float = 0

    def add(self, row: asyncpg.Record) -> None:
        self.analysed += row["analysed"] or 0
        self.congested += row["congested"] or 0
        self.speed_sum += row["speed_sum"] or 0

    @property
    def average_speed(self) -> float | None:
        return round(self.speed_sum / self.analysed, 2) if self.analysed else None

    @property
    def congestion_rate(self) -> float | None:
        return round(self.congested / self.analysed, 4) if self.analysed else None


@asynccontextmanager
async def open_connection(
    pool: asyncpg.Pool, subject: str = "Traffic analytics"
) -> AsyncIterator[asyncpg.Connection]:
    """Yield a connection and report failures as unavailable, named by the subject."""
    try:
        async with pool.acquire() as connection:
            yield connection
    except (asyncpg.PostgresError, asyncpg.InterfaceError, OSError, TimeoutError) as exc:
        logger.warning("%s could not be read: %r", subject, exc)
        raise ServiceUnavailableError(
            f"{subject} are temporarily unavailable"
        ) from exc


async def read_dataset(connection: asyncpg.Connection) -> tuple[int, Dataset]:
    row = await connection.fetchrow(DATASET_QUERY, DATASET_SLUG)
    if row is None:
        raise ServiceUnavailableError("Traffic data has not been loaded")
    method = json.loads(row["method"])
    zone = ZoneInfo(row["time_zone"])

    def get_local_date(time: datetime) -> date:
        return time.astimezone(zone).date()

    return row["id"], Dataset(
        name=row["title"],
        label=row["label"],
        region=row["region"],
        time_zone=row["time_zone"],
        first_date=get_local_date(row["first_reading_at"]),
        last_date=get_local_date(row["last_reading_at"]),
        licence=row["licence"],
        licence_url=row["licence_url"],
        source_url=row["url"],
        congestion_ratio=method["congestion_ratio"],
        free_flow_percentile=method["free_flow_percentile"],
    )


def select(dataset: Dataset, filters: Filters) -> Selection:
    start = max(filters.start_date or dataset.first_date, dataset.first_date)
    end = min(filters.end_date or dataset.last_date, dataset.last_date)
    if start > end:
        raise NoDataForDatesError(
            f"The data covers {dataset.first_date} to {dataset.last_date}"
        )
    return Selection(start_date=start, end_date=end, day_type=filters.day_type)


def get_arguments(selection: Selection) -> tuple[date, date, list[int]]:
    weekdays = list(WEEKDAYS[selection.day_type])
    return selection.start_date, selection.end_date, weekdays


def build_series(
    rows: list[asyncpg.Record], selection: Selection
) -> list[ProfileSeries]:
    """Return 24 hours for weekdays, weekends or both, as selected."""
    series = []
    for day_type in ("weekday", "weekend"):
        if selection.day_type not in ("all", day_type):
            continue
        totals = [Total() for _ in range(24)]
        for row in rows:
            if row["iso_weekday"] in WEEKDAYS[day_type]:
                totals[row["local_hour"]].add(row)
        hours = [
            ProfileHour(
                hour=hour,
                average_speed_kmh=total.average_speed,
                congestion_rate=total.congestion_rate,
            )
            for hour, total in enumerate(totals)
        ]
        series.append(ProfileSeries(day_type=day_type, hours=hours))
    return series


def find_worst_hour(rows: list[asyncpg.Record]) -> WorstHour | None:
    totals = [Total() for _ in range(24)]
    for row in rows:
        totals[row["local_hour"]].add(row)
    known = [(hour, total) for hour, total in enumerate(totals) if total.analysed]
    if not known:
        return None
    hour, worst = max(known, key=lambda item: item[1].congested / item[1].analysed)
    if not worst.congested:
        return None
    return WorstHour(
        hour=hour,
        congestion_rate=worst.congestion_rate,
        average_speed_kmh=worst.average_speed,
    )


def build_distribution(rows: list[asyncpg.Record]) -> list[SpeedBin]:
    """Return every bin between the lowest and highest, including empty ones."""
    if not rows:
        return []
    counts = {row["from_kmh"]: row["readings"] for row in rows}
    total = sum(counts.values())
    return [
        SpeedBin(
            from_kmh=start,
            to_kmh=start + SPEED_BIN_KMH,
            share=round(counts.get(start, 0) / total, 5),
        )
        for start in range(min(counts), max(counts) + 1, SPEED_BIN_KMH)
    ]


def build_sensor(row: asyncpg.Record) -> SensorSpeed:
    total = Total()
    total.add(row)
    speed, free_flow = total.average_speed, row["free_flow_kmh"]
    return SensorSpeed(
        sensor_id=row["external_id"],
        freeway=row["freeway"],
        direction=row["direction"],
        latitude=row["latitude"],
        longitude=row["longitude"],
        free_flow_kmh=free_flow,
        average_speed_kmh=speed,
        speed_ratio=round(speed / free_flow, 4) if speed and free_flow else None,
        congestion_rate=total.congestion_rate,
        coverage=round(row["analysed"] / row["total"], 4) if row["total"] else 0,
    )


async def read_summary(pool: asyncpg.Pool, filters: Filters) -> Summary:
    async with open_connection(pool) as connection:
        source, dataset = await read_dataset(connection)
        selection = select(dataset, filters)
        arguments = source, *get_arguments(selection)
        totals = await connection.fetchrow(TOTALS_QUERY, *arguments)
        hours = await connection.fetch(WEEKDAY_HOURS_QUERY, *arguments)
        bins = await connection.fetch(SPEED_BINS_QUERY, *arguments)
        sensors = await connection.fetch(SENSORS_QUERY, *arguments, None)
        patterns = await connection.fetch(PATTERNS_QUERY, source)
    total = Total()
    total.add(totals)
    values: dict[str, Any] = {row["name"]: json.loads(row["value"]) for row in patterns}
    return Summary(
        dataset=dataset,
        selection=selection,
        days=totals["days"],
        sensors=sum(row["analysed"] > 0 for row in sensors),
        analysed_readings=total.analysed,
        average_speed_kmh=total.average_speed,
        congestion_rate=total.congestion_rate,
        worst_hour=find_worst_hour(hours),
        coverage=round(total.analysed / totals["total"], 4) if totals["total"] else 0,
        speed_distribution=build_distribution(bins),
        full_period=Patterns.model_validate(values),
    )


async def read_weekday_hours(
    pool: asyncpg.Pool, filters: Filters
) -> tuple[Selection, list[asyncpg.Record]]:
    async with open_connection(pool) as connection:
        source, dataset = await read_dataset(connection)
        selection = select(dataset, filters)
        rows = await connection.fetch(
            WEEKDAY_HOURS_QUERY, source, *get_arguments(selection)
        )
    return selection, rows


async def read_hourly_profile(pool: asyncpg.Pool, filters: Filters) -> HourlyProfile:
    selection, rows = await read_weekday_hours(pool, filters)
    return HourlyProfile(selection=selection, series=build_series(rows, selection))


async def read_heatmap(pool: asyncpg.Pool, filters: Filters) -> Heatmap:
    """Return one cell for every selected weekday and hour, empty if without data."""
    selection, rows = await read_weekday_hours(pool, filters)
    totals = {
        (weekday, hour): Total()
        for weekday in WEEKDAYS[selection.day_type]
        for hour in range(24)
    }
    for row in rows:
        totals[row["iso_weekday"], row["local_hour"]].add(row)
    return Heatmap(
        selection=selection,
        cells=[
            HeatmapCell(
                iso_weekday=weekday,
                hour=hour,
                average_speed_kmh=total.average_speed,
                congestion_rate=total.congestion_rate,
            )
            for (weekday, hour), total in totals.items()
        ],
    )


async def read_sensors(
    pool: asyncpg.Pool, filters: Filters, min_coverage: float, limit: int
) -> SensorList:
    """List the most congested sensors first and those without data last."""
    async with open_connection(pool) as connection:
        source, dataset = await read_dataset(connection)
        selection = select(dataset, filters)
        rows = await connection.fetch(
            SENSORS_QUERY, source, *get_arguments(selection), None
        )
    sensors = [
        sensor for row in rows if (sensor := build_sensor(row)).coverage >= min_coverage
    ]
    sensors.sort(
        key=lambda sensor: (
            sensor.congestion_rate is None,
            -(sensor.congestion_rate or 0),
            sensor.sensor_id,
        )
    )
    return SensorList(
        selection=selection,
        min_coverage=min_coverage,
        total=len(sensors),
        sensors=sensors[:limit],
    )


async def read_sensor(
    pool: asyncpg.Pool, filters: Filters, sensor_id: str
) -> SensorDetail:
    async with open_connection(pool) as connection:
        source, dataset = await read_dataset(connection)
        selection = select(dataset, filters)
        arguments = get_arguments(selection)
        row = await connection.fetchrow(SENSORS_QUERY, source, *arguments, sensor_id)
        if row is None:
            raise SensorNotFoundError(sensor_id)
        hours = await connection.fetch(
            SENSOR_HOURS_QUERY, row["id"], *arguments, dataset.time_zone
        )
    return SensorDetail(
        selection=selection,
        sensor=build_sensor(row),
        lanes=row["lanes"],
        series=build_series(hours, selection),
    )
