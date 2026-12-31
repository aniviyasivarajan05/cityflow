"""Reads alerts of unusual traffic and changes their status.

The alerts package finds them in historical readings and on simulated days. No detection runs
while a request is answered.
"""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID

import asyncpg

from app.core.config import Settings
from app.schemas.alerts import (
    AlertDetails,
    AlertList,
    AlertPlace,
    AlertPoint,
    AlertPoints,
    AlertsInfo,
    AlertSummary,
    Counts,
    Figures,
    HistoricalEvaluation,
    Kind,
    Limits,
    Severity,
    SimulatedEvaluation,
    Source,
    SourceInfo,
    SpeedPoint,
    Status,
    StatusChange,
    StatusRequest,
)
from app.schemas.network import LineString
from app.services.analytics import open_connection
from app.services.errors import ServiceUnavailableError

NOT_LOADED = "Alerts have not been loaded"
LABELS: dict[Source, str] = {
    "historical_replay": "Historical replay, 2017",
    "simulated": "Simulated traffic",
}

SOURCES_QUERY = "SELECT * FROM alerts.sources ORDER BY source"
COUNTS_QUERY = """
SELECT source, kind, severity, status, count(*) AS alerts
FROM alerts.alerts GROUP BY source, kind, severity, status
"""
# The dates of a historical alert are local, like those on the page.
MATCHING = """
FROM alerts.alerts
WHERE source = $1
    AND ($2::text[] IS NULL OR kind = ANY($2))
    AND ($3::text[] IS NULL OR severity = ANY($3))
    AND ($4::text[] IS NULL OR status = ANY($4))
    AND ($5::date IS NULL OR (started_at AT TIME ZONE $8)::date >= $5)
    AND ($6::date IS NULL OR (started_at AT TIME ZONE $8)::date <= $6)
    AND ($7::int IS NULL OR simulated_day = $7)
"""
POINT_COLUMNS = """
id, kind, severity, status, place,
    ST_Y(location) AS latitude, ST_X(location) AS longitude
"""
SUMMARY_COLUMNS = f"""
{POINT_COLUMNS}, source, level, started_at, detected_at, ended_at, simulated_day,
    start_minute, detected_minute, end_minute, reason, figures, outdated
"""
BY_TIME = "started_at DESC, simulated_day, start_minute, id"
ORDERS = {
    "time": BY_TIME,
    "severity": f"array_position(ARRAY['high', 'medium', 'low'], severity), {BY_TIME}",
}
DETAILS_QUERY = f"""
SELECT {SUMMARY_COLUMNS}, places, series FROM alerts.alerts WHERE id = $1
"""
HISTORY_QUERY = """
SELECT from_status, to_status, note, changed_at FROM alerts.status_changes
WHERE alert_id = $1 ORDER BY id DESC
"""
GEOMETRY_QUERY = """
SELECT s.id, ST_AsGeoJSON(s.path, 6) AS geometry
FROM network.segments s JOIN network.networks n ON n.id = s.network_id
WHERE n.city = $1 AND s.id = ANY($2)
"""
LOCK_QUERY = "SELECT status FROM alerts.alerts WHERE id = $1 FOR UPDATE"
CHANGE_QUERY = """
WITH change AS (
    INSERT INTO alerts.status_changes (alert_id, from_status, to_status, note)
    VALUES ($1, $2, $3, $4) RETURNING alert_id, to_status, changed_at
)
UPDATE alerts.alerts a SET status = c.to_status, status_changed_at = c.changed_at
FROM change c WHERE a.id = c.alert_id
"""


class UnknownAlertError(Exception):
    pass


class StatusConflictError(Exception):
    """The message is returned to API clients."""


@dataclass(frozen=True)
class Filters:
    kinds: list[Kind] | None = None
    severities: list[Severity] | None = None
    statuses: list[Status] | None = None
    first_date: date | None = None
    last_date: date | None = None
    simulated_day: int | None = None


@asynccontextmanager
async def open_alerts(
    pool: asyncpg.Pool,
) -> AsyncIterator[tuple[asyncpg.Connection, dict[str, asyncpg.Record]]]:
    async with open_connection(pool, "Alerts") as connection:
        try:
            rows = await connection.fetch(SOURCES_QUERY)
        except (asyncpg.UndefinedTableError, asyncpg.InvalidSchemaNameError):
            rows = []
        if not rows:
            raise ServiceUnavailableError(NOT_LOADED)
        yield connection, {row["source"]: row for row in rows}


def get_time_zone(sources: dict[str, asyncpg.Record], source: str) -> str | None:
    if source not in sources:
        raise ServiceUnavailableError(NOT_LOADED)
    return json.loads(sources[source]["details"]).get("time_zone")


def format_minute(minute: int | None) -> str | None:
    return None if minute is None else f"{minute // 60:02d}:{minute % 60:02d}"


def count(rows: list[asyncpg.Record], name: str, keys: tuple[str, ...]) -> dict[str, int]:
    return {key: sum(row["alerts"] for row in rows if row[name] == key) for key in keys}


def describe_source(row: asyncpg.Record, rows: list[asyncpg.Record]) -> SourceInfo:
    details = json.loads(row["details"])
    evaluation = details["evaluation"]
    historical = simulated = None
    if row["source"] == "historical_replay":
        historical = HistoricalEvaluation(**evaluation, methods=details["methods"])
    else:
        simulated = SimulatedEvaluation(
            incidents=evaluation["found"] + evaluation["missed"],
            found=evaluation["found"],
            missed=evaluation["missed"],
            false_alerts=evaluation["false"],
            normal_days=details["normal_days"],
        )
    first, last = details.get("local_dates", (None, None))
    return SourceInfo(
        source=row["source"],
        label=LABELS[row["source"]],
        version=row["version"],
        loaded_at=row["loaded_at"],
        method=details["method"],
        limits=Limits.model_validate(details["limits"]),
        total=sum(part["alerts"] for part in rows),
        counts=Counts(
            kind=count(rows, "kind", Kind.__args__),
            severity=count(rows, "severity", Severity.__args__),
            status=count(rows, "status", Status.__args__),
        ),
        time_zone=details.get("time_zone"),
        first_date=first,
        last_date=last,
        simulated_days=details.get("days"),
        data=details.get("data"),
        historical=historical,
        simulated=simulated,
    )


async def read_info(pool: asyncpg.Pool) -> AlertsInfo:
    async with open_alerts(pool) as (connection, sources):
        counts = await connection.fetch(COUNTS_QUERY)
    return AlertsInfo(
        sources=[
            describe_source(row, [part for part in counts if part["source"] == source])
            for source, row in sources.items()
        ]
    )


def read_point(row: asyncpg.Record) -> dict[str, Any]:
    return {name: row[name] for name in AlertPoint.model_fields}


def read_summary(row: asyncpg.Record) -> dict[str, Any]:
    if row["started_at"] is not None:
        waiting = int((row["detected_at"] - row["started_at"]).total_seconds() // 60)
    else:
        waiting = row["detected_minute"] - row["start_minute"]
    same = ("source", "level", "started_at", "detected_at", "ended_at", "simulated_day")
    return {
        **read_point(row),
        **{name: row[name] for name in same},
        "start_time": format_minute(row["start_minute"]),
        "detected_time": format_minute(row["detected_minute"]),
        "end_time": format_minute(row["end_minute"]),
        "detection_minutes": waiting,
        "reason": row["reason"],
        "figures": Figures.model_validate_json(row["figures"]),
        "outdated": row["outdated"],
    }


def list_values(source: Source, filters: Filters, time_zone: str | None) -> list[Any]:
    return [
        source,
        filters.kinds or None,
        filters.severities or None,
        filters.statuses or None,
        filters.first_date,
        filters.last_date,
        filters.simulated_day,
        time_zone or "UTC",
    ]


async def list_alerts(
    pool: asyncpg.Pool, source: Source, filters: Filters, sort: str, limit: int, offset: int
) -> AlertList:
    async with open_alerts(pool) as (connection, sources):
        time_zone = get_time_zone(sources, source)
        values = list_values(source, filters, time_zone)
        # One view of the data, so the total fits the page.
        async with connection.transaction(isolation="repeatable_read", readonly=True):
            total = await connection.fetchval(f"SELECT count(*) {MATCHING}", *values)
            rows = await connection.fetch(
                f"SELECT {SUMMARY_COLUMNS} {MATCHING} ORDER BY {ORDERS[sort]} "
                "LIMIT $9 OFFSET $10",
                *values,
                limit,
                offset,
            )
    return AlertList(
        source=source,
        time_zone=time_zone,
        total=total,
        limit=limit,
        offset=offset,
        alerts=[AlertSummary(**read_summary(row)) for row in rows],
    )


async def list_points(pool: asyncpg.Pool, source: Source, filters: Filters) -> AlertPoints:
    async with open_alerts(pool) as (connection, sources):
        values = list_values(source, filters, get_time_zone(sources, source))
        rows = await connection.fetch(
            f"SELECT {POINT_COLUMNS} {MATCHING} ORDER BY {BY_TIME}", *values
        )
    return AlertPoints(source=source, points=[AlertPoint(**read_point(row)) for row in rows])


def read_series(text: str) -> list[SpeedPoint]:
    columns = json.loads(text)
    times = columns.get("times") or [None] * len(columns["minutes"])
    minutes = columns.get("minutes") or [None] * len(times)
    return [
        SpeedPoint(
            at=at,
            time=format_minute(minute),
            actual_kmh=actual,
            normal_kmh=normal,
            normal_low_kmh=low,
        )
        for at, minute, actual, normal, low in zip(
            times,
            minutes,
            columns["actual_kmh"],
            columns["normal_kmh"],
            columns["normal_low_kmh"],
            strict=True,
        )
    ]


async def fetch_details(
    connection: asyncpg.Connection,
    sources: dict[str, asyncpg.Record],
    settings: Settings,
    number: UUID,
) -> AlertDetails:
    row = await connection.fetchrow(DETAILS_QUERY, number)
    if row is None:
        raise UnknownAlertError
    history = await connection.fetch(HISTORY_QUERY, number)
    places = json.loads(row["places"])
    shapes: dict[str, LineString] = {}
    simulated = row["source"] == "simulated"
    if simulated:
        numbers = [int(place["id"]) for place in places]
        shapes = {
            str(road["id"]): LineString.model_validate_json(road["geometry"])
            for road in await connection.fetch(GEOMETRY_QUERY, settings.city_name, numbers)
        }
    return AlertDetails(
        **read_summary(row),
        time_zone=get_time_zone(sources, row["source"]),
        interval_minutes=15 if simulated else 5,
        sites=[
            AlertPlace(
                **place,
                start_time=format_minute(place.get("start_minute")),
                end_time=format_minute(place.get("end_minute")),
                geometry=shapes.get(place["id"]),
            )
            for place in places
        ],
        series=read_series(row["series"]),
        history=[StatusChange(**change) for change in history],
    )


async def read_alert(pool: asyncpg.Pool, settings: Settings, number: UUID) -> AlertDetails:
    async with open_alerts(pool) as (connection, sources):
        return await fetch_details(connection, sources, settings, number)


async def change_status(
    pool: asyncpg.Pool, settings: Settings, number: UUID, request: StatusRequest
) -> AlertDetails:
    """Change the status and write the history in one transaction."""
    async with open_alerts(pool) as (connection, sources), connection.transaction():
        # The lock makes a second change wait, so none is lost.
        status = await connection.fetchval(LOCK_QUERY, number)
        if status is None:
            raise UnknownAlertError
        if request.expected_status not in (None, status):
            raise StatusConflictError(
                f"The status was changed to {status} in the meantime. Check the alert again"
            )
        if request.status == status:
            raise StatusConflictError(f"The alert already has the status {status}")
        await connection.execute(CHANGE_QUERY, number, status, request.status, request.note)
        return await fetch_details(connection, sources, settings, number)
