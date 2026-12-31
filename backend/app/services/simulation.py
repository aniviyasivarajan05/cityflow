"""Reads simulated traffic. The simulation package loads it into the database."""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import asyncpg

from app.core.config import Settings
from app.schemas.network import LineString
from app.schemas.simulation import (
    Assumption,
    NetworkInterval,
    NetworkState,
    SeedRun,
    SegmentDay,
    SegmentInterval,
    SegmentState,
    SimulatedRoad,
    SimulatedRoads,
    SimulationInfo,
    SlowRoad,
    Spread,
    StudyArea,
)
from app.services.analytics import open_connection
from app.services.errors import ServiceUnavailableError

NOT_LOADED = "Simulated traffic has not been loaded"
SLOWEST_ROADS = 10
# The speed on shorter segments depends on single vehicles that stop at a junction.
SHORTEST_LISTED_M = 30

# Results that belong to an earlier road network are not shown.
RUN_QUERY = """
SELECT r.*, n.data_date
FROM simulation.runs r
JOIN network.networks n ON n.id = r.network_id AND n.sha256 = r.network_sha256
WHERE n.city = $1
"""
SEEDS_QUERY = "SELECT * FROM simulation.seed_runs WHERE run_id = $1 ORDER BY seed"
AREA_QUERY = """
SELECT * FROM simulation.network_intervals
WHERE run_id = $1 AND ($2::smallint IS NULL OR minute = $2) ORDER BY minute
"""
ROADS_QUERY = """
SELECT s.id, s.name, s.road_class, s.length_m, r.free_flow_kmh, r.problem,
    ST_AsGeoJSON(s.path, 6) AS geometry
FROM simulation.segments r
JOIN network.segments s ON s.network_id = r.network_id AND s.id = r.segment_id
WHERE r.run_id = $1 ORDER BY s.id
"""
STATE_QUERY = """
SELECT i.*, s.name, s.road_class, s.length_m
FROM simulation.segment_intervals i
JOIN simulation.segments r ON r.run_id = i.run_id AND r.segment_id = i.segment_id
JOIN network.segments s ON s.network_id = r.network_id AND s.id = r.segment_id
WHERE i.run_id = $1 AND i.minute = $2 ORDER BY i.segment_id
"""
SEGMENT_QUERY = """
SELECT s.id, s.name, s.road_class, s.oneway, s.length_m, r.free_flow_kmh, r.problem
FROM simulation.segments r
JOIN network.segments s ON s.network_id = r.network_id AND s.id = r.segment_id
WHERE r.run_id = $1 AND r.segment_id = $2
"""
DAY_QUERY = """
SELECT * FROM simulation.segment_intervals
WHERE run_id = $1 AND segment_id = $2 ORDER BY minute
"""


class NoResultsError(Exception):
    """The road segment is unknown or outside the study area."""


class UnknownTimeError(Exception):
    """No interval starts at this time. The message names the valid times."""


@asynccontextmanager
async def open_run(
    pool: asyncpg.Pool, city: str
) -> AsyncIterator[tuple[asyncpg.Connection, asyncpg.Record]]:
    # All queries see the same results, even if they are replaced in the meantime.
    async with (
        open_connection(pool, "Simulated roads") as connection,
        connection.transaction(isolation="repeatable_read", readonly=True),
    ):
        try:
            run = await connection.fetchrow(RUN_QUERY, city)
        except (asyncpg.UndefinedTableError, asyncpg.InvalidSchemaNameError):
            run = None
        if run is None:
            raise ServiceUnavailableError(NOT_LOADED)
        yield connection, run


async def find_version(pool: asyncpg.Pool, settings: Settings) -> str:
    """Changes whenever the stored results are replaced."""
    async with open_run(pool, settings.city_name) as (_, run):
        return f"{run['version']}-{run['loaded_at'].timestamp():.0f}"


def format_minute(minute: int) -> str:
    return f"{minute // 60:02}:{minute % 60:02}"


def parse_time(time: str, run: asyncpg.Record) -> int:
    hours, minutes = time.split(":")
    minute = int(hours) * 60 + int(minutes)
    step, last = run["interval_minutes"], run["end_minute"] - run["interval_minutes"]
    if not run["start_minute"] <= minute <= last or (minute - run["start_minute"]) % step:
        raise UnknownTimeError(
            f"The time must be from {format_minute(run['start_minute'])} to "
            f"{format_minute(last)} in steps of {step} minutes"
        )
    return minute


def read_number(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(value, digits)


def read_area(row: asyncpg.Record) -> NetworkInterval:
    def spread(name: str, digits: int = 1) -> Spread:
        return Spread(
            mean=read_number(row[name], digits), sd=read_number(row[f"{name}_sd"], digits)
        )

    return NetworkInterval(
        time=format_minute(row["minute"]),
        speed_kmh=spread("speed_kmh"),
        vehicles=spread("vehicles", 2),
        queue_vehicles=spread("queue_vehicles", 2),
        congested_share=spread("congested_share", 4),
    )


def has_speed(row: asyncpg.Record, run: asyncpg.Record) -> bool:
    return row["speed_kmh"] is not None and row["vehicles"] >= run["few_vehicles"]


def read_state(row: asyncpg.Record, run: asyncpg.Record) -> SegmentState:
    known = has_speed(row, run)
    return SegmentState(
        id=row["segment_id"],
        status="speed" if known else "few_vehicles",
        vehicles=round(row["vehicles"], 1),
        speed_kmh=read_number(row["speed_kmh"], 1) if known else None,
        speed_ratio=read_number(row["speed_ratio"], 3) if known else None,
        queue_vehicles=round(row["queue_vehicles"], 2),
    )


async def read_info(pool: asyncpg.Pool, settings: Settings) -> SimulationInfo:
    async with open_run(pool, settings.city_name) as (connection, run):
        seeds = await connection.fetch(SEEDS_QUERY, run["id"])
        area = await connection.fetch(AREA_QUERY, run["id"], None)
    results = json.loads(run["results"])
    network = results["network"]
    trips = [seed["demand"]["trips"] for seed in results["seeds"]]
    return SimulationInfo(
        program=run["program"],
        version=run["version"],
        loaded_at=run["loaded_at"],
        network_data_date=run["data_date"],
        first_time=format_minute(run["start_minute"]),
        last_time=format_minute(run["end_minute"] - run["interval_minutes"]),
        interval_minutes=run["interval_minutes"],
        few_vehicles=run["few_vehicles"],
        congestion_ratio=results["congestion_ratio"],
        trips_per_seed=round(sum(trips) / len(trips)),
        area=StudyArea(
            **network["study_area"],
            segments=network["matching"]["segments"],
            length_km=round(network["matching"]["length_km"], 1),
            matched_length_share=round(network["matching"]["matched_length_share"], 4),
            segments_without_traffic=results["roads"]["without_traffic"],
        ),
        seeds=[
            SeedRun(**{name: row[name] for name in SeedRun.model_fields}) for row in seeds
        ],
        intervals=[read_area(row) for row in area],
        assumptions=[Assumption(**item) for item in json.loads(run["assumptions"])],
    )


async def read_roads(pool: asyncpg.Pool, settings: Settings) -> SimulatedRoads:
    async with open_run(pool, settings.city_name) as (connection, run):
        rows = await connection.fetch(ROADS_QUERY, run["id"])
    return SimulatedRoads(
        version=run["version"],
        roads=[
            SimulatedRoad(
                id=row["id"],
                name=row["name"],
                road_class=row["road_class"],
                length_m=round(row["length_m"], 1),
                free_flow_kmh=read_number(row["free_flow_kmh"], 1),
                problem=row["problem"],
                geometry=LineString.model_validate_json(row["geometry"]),
            )
            for row in rows
        ],
    )


async def read_network(pool: asyncpg.Pool, settings: Settings, time: str) -> NetworkState:
    async with open_run(pool, settings.city_name) as (connection, run):
        minute = parse_time(time, run)
        rows = await connection.fetch(STATE_QUERY, run["id"], minute)
        area = await connection.fetchrow(AREA_QUERY, run["id"], minute)
    judged = [row for row in rows if has_speed(row, run)]
    listed = [row for row in judged if row["length_m"] >= SHORTEST_LISTED_M]
    listed.sort(key=lambda row: (row["speed_ratio"], row["segment_id"]))
    return NetworkState(
        version=run["version"],
        time=format_minute(minute),
        until=format_minute(minute + run["interval_minutes"]),
        summary=read_area(area),
        judged_segments=len(judged),
        segments=[read_state(row, run) for row in rows],
        slowest=[
            SlowRoad(
                **read_state(row, run).model_dump(),
                name=row["name"],
                road_class=row["road_class"],
                length_m=round(row["length_m"], 1),
            )
            for row in listed[:SLOWEST_ROADS]
        ],
    )


async def read_segment(
    pool: asyncpg.Pool, settings: Settings, segment_id: int
) -> SegmentDay:
    async with open_run(pool, settings.city_name) as (connection, run):
        segment = await connection.fetchrow(SEGMENT_QUERY, run["id"], segment_id)
        rows = await connection.fetch(DAY_QUERY, run["id"], segment_id)
    if segment is None:
        raise NoResultsError(segment_id)

    def read_interval(row: asyncpg.Record) -> SegmentInterval:
        known = has_speed(row, run)
        speed = (row["speed_kmh"], row["speed_sd"]) if known else (None, None)
        return SegmentInterval(
            time=format_minute(row["minute"]),
            status="speed" if known else "few_vehicles",
            vehicles=Spread(
                mean=round(row["vehicles"], 1), sd=read_number(row["vehicles_sd"], 1)
            ),
            speed_kmh=Spread(mean=read_number(speed[0], 1), sd=read_number(speed[1], 1)),
            speed_ratio=read_number(row["speed_ratio"], 3) if known else None,
            queue_vehicles=Spread(
                mean=round(row["queue_vehicles"], 2), sd=read_number(row["queue_sd"])
            ),
            waiting_seconds=read_number(row["waiting_seconds"], 1) if known else None,
        )

    return SegmentDay(
        version=run["version"],
        id=segment["id"],
        name=segment["name"],
        road_class=segment["road_class"],
        oneway=segment["oneway"],
        length_m=round(segment["length_m"], 1),
        free_flow_kmh=read_number(segment["free_flow_kmh"], 1),
        problem=segment["problem"],
        intervals=[read_interval(row) for row in rows],
    )
