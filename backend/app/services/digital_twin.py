"""Checks, queues and reads scenarios. A separate worker of the simulation runs them."""

import asyncio
import json
import logging
from collections.abc import Collection, Iterable
from typing import Any
from uuid import UUID

import asyncpg
from redis.exceptions import RedisError

from app.core.config import Settings
from app.database.redis import open_redis
from app.schemas.digital_twin import (
    Closure,
    CreatedScenario,
    DemandLevel,
    Limits,
    ScenarioDetails,
    ScenarioList,
    ScenarioRequest,
    ScenarioResults,
    ScenarioSummary,
    SegmentChange,
    TwinInfo,
    TwinRoad,
    TwinRoads,
    WorkerStatus,
)
from app.schemas.network import LineString
from app.services.analytics import open_connection
from app.services.errors import ServiceUnavailableError
from app.services.simulation import format_minute

logger = logging.getLogger(__name__)

# The worker uses the same keys.
QUEUE_KEY = "cityflow:digital-twin:queue"
WORKER_KEY = "cityflow:digital-twin:worker"
QUEUE_TIMEOUT_SECONDS = 2
QUEUE_ERRORS = (TimeoutError, OSError, RedisError)
SUBJECT = "Scenarios"
NOT_LOADED = "The Digital Twin has not been set up"
STEP_MINUTES = 15
MOST_WAITING = 10
MOST_LISTED = 50
NAMED_ROADS = 3

SETTINGS_QUERY = """
SELECT t.*, n.data_date
FROM simulation.twin_settings t
JOIN network.networks n ON n.id = t.network_id AND n.sha256 = t.network_sha256
WHERE n.city = $1
"""
TIMES_QUERY = """
SELECT level, sum(seconds) / sum(window_end - window_start + $2::integer) AS seconds
FROM simulation.scenarios
WHERE network_id = $1 AND state = 'finished' AND NOT baseline_reused
GROUP BY level
"""
ROADS_QUERY = """
SELECT id, name, road_class, length_m, ST_AsGeoJSON(path, 6) AS geometry
FROM network.segments WHERE network_id = $1 AND id = ANY($2::bigint[]) ORDER BY id
"""
SUMMARY_COLUMNS = """
id, version, name, example, level, closures, closure_start, closure_end, window_start,
window_end, state, cancel_requested, progress, step, error, created_at, finished_at, seconds,
baseline_reused
"""
LIST_QUERY = f"""
SELECT {SUMMARY_COLUMNS} FROM simulation.scenarios
WHERE network_id = $1 ORDER BY created_at DESC, id LIMIT $2
"""
SCENARIO_QUERY = f"""
SELECT {SUMMARY_COLUMNS}, results FROM simulation.scenarios
WHERE network_id = $1 AND id = $2
"""
SEGMENTS_QUERY = """
SELECT * FROM simulation.scenario_segments WHERE scenario_id = $1 ORDER BY segment_id
"""
CONTENT = (
    "closures",
    "closure_start",
    "closure_end",
    "window_start",
    "window_end",
    "level",
)
SAME_QUERY = f"""
SELECT {SUMMARY_COLUMNS} FROM simulation.scenarios
WHERE network_id = $1 AND version = $2 AND closures = $3::jsonb AND closure_start = $4
    AND closure_end = $5 AND window_start = $6 AND window_end = $7 AND level = $8
    AND state IN ('queued', 'running', 'finished')
"""
WAITING_QUERY = """
SELECT count(*) FROM simulation.scenarios WHERE network_id = $1 AND state = 'queued'
"""
ADD_QUERY = f"""
INSERT INTO simulation.scenarios (network_id, version, {", ".join(CONTENT)}, name)
VALUES ($1, $2, $3::jsonb, $4, $5, $6, $7, $8, $9)
ON CONFLICT DO NOTHING RETURNING {SUMMARY_COLUMNS}
"""
REMOVE_QUERY = "DELETE FROM simulation.scenarios WHERE id = $1 AND state = 'queued'"
# Without a worker nobody would act on the request, so the scenario ends at once.
CANCEL_QUERY = f"""
UPDATE simulation.scenarios SET
    cancel_requested = true,
    state = CASE WHEN state = 'queued' OR $3 THEN 'cancelled' ELSE state END,
    finished_at = CASE WHEN state = 'queued' OR $3 THEN now() END,
    step = CASE WHEN state = 'queued' OR $3 THEN NULL ELSE step END
WHERE network_id = $1 AND id = $2 AND state IN ('queued', 'running')
RETURNING {SUMMARY_COLUMNS}
"""


class InvalidScenarioError(Exception):
    """The scenario breaks a rule. The message explains which one."""


class QueueFullError(Exception):
    """Too many scenarios are waiting."""


class UnknownScenarioError(Exception):
    """There is no such scenario for the stored road network."""


class NotCancellableError(Exception):
    """The scenario has already ended."""


async def fetch_settings(connection: asyncpg.Connection, city: str) -> asyncpg.Record:
    try:
        row = await connection.fetchrow(SETTINGS_QUERY, city)
    except (asyncpg.UndefinedTableError, asyncpg.InvalidSchemaNameError):
        row = None
    if row is None:
        raise ServiceUnavailableError(NOT_LOADED)
    return row


async def read_worker(settings: Settings) -> WorkerStatus:
    try:
        async with asyncio.timeout(QUEUE_TIMEOUT_SECONDS), open_redis(settings) as redis:
            alive = await redis.exists(WORKER_KEY)
    except QUEUE_ERRORS as exc:
        logger.warning("The queue cannot be reached: %r", exc)
        return WorkerStatus(state="unknown")
    return WorkerStatus(state="running" if alive else "stopped")


async def add_to_queue(settings: Settings, number: UUID) -> None:
    async with asyncio.timeout(QUEUE_TIMEOUT_SECONDS), open_redis(settings) as redis:
        await redis.rpush(QUEUE_KEY, str(number))


def read_summary(row: asyncpg.Record, version: str) -> ScenarioSummary:
    values = dict(row)
    for name in ("closure_start", "closure_end", "window_start", "window_end"):
        values[name] = format_minute(values[name])
    values["closures"] = json.loads(values["closures"])
    return ScenarioSummary(**values, outdated=row["version"] != version)


async def read_info(pool: asyncpg.Pool, settings: Settings) -> TwinInfo:
    async with open_connection(pool, SUBJECT) as connection:
        row = await fetch_settings(connection, settings.city_name)
        content = json.loads(row["settings"])
        runs = content["runs"]
        extra = runs["warm_up_minutes"] + runs["clearing_minutes"]
        times = dict(await connection.fetch(TIMES_QUERY, row["network_id"], extra))
    return TwinInfo(
        program=content.get("program"),
        version=row["version"],
        network_data_date=row["data_date"],
        limits=Limits(
            **content["limits"],
            most_waiting=MOST_WAITING,
            time_limit_minutes=runs["time_limit_minutes"],
        ),
        levels=[
            DemandLevel(
                **level,
                seconds_per_minute=(
                    round(times[level["key"]], 2) if level["key"] in times else None
                ),
            )
            for level in content["levels"]
        ],
        seeds=len(runs["seeds"]),
        warm_up_minutes=runs["warm_up_minutes"],
        clearing_minutes=runs["clearing_minutes"],
        informed_share=content["informed_share"],
    )


def list_directions(graph: dict[str, Any]) -> dict[int, set[str]]:
    directions: dict[int, set[str]] = {}
    for segment, backward, _ in graph["arcs"]:
        directions.setdefault(segment, set()).add("backward" if backward else "forward")
    return directions


async def read_roads(pool: asyncpg.Pool, settings: Settings) -> TwinRoads:
    async with open_connection(pool, SUBJECT) as connection:
        row = await fetch_settings(connection, settings.city_name)
        directions = list_directions(json.loads(row["graph"]))
        roads = await connection.fetch(ROADS_QUERY, row["network_id"], list(directions))
    return TwinRoads(
        version=row["version"],
        roads=[
            TwinRoad(
                id=road["id"],
                name=road["name"],
                road_class=road["road_class"],
                length_m=round(road["length_m"], 1),
                directions=sorted(directions[road["id"]], reverse=True),
                geometry=LineString.model_validate_json(road["geometry"]),
            )
            for road in roads
        ],
    )


# Checks


def parse_minutes(time: str) -> int:
    hours, minutes = time.split(":")
    return int(hours) * 60 + int(minutes)


def check_times(request: ScenarioRequest, limits: dict[str, Any]) -> tuple[int, ...]:
    times = tuple(
        parse_minutes(value)
        for value in (
            request.closure_start,
            request.closure_end,
            request.window_start,
            request.window_end,
        )
    )
    start, end, first, last = times
    if any(time % STEP_MINUTES for time in times):
        raise InvalidScenarioError(f"Times must be in steps of {STEP_MINUTES} minutes")
    if first >= last or start >= end:
        raise InvalidScenarioError("The end must be later than the start")
    if not first <= start or not end <= last:
        raise InvalidScenarioError("The closure must lie within the time window")
    for subject, minutes, name in (
        ("time window", last - first, "window"),
        ("closure", end - start, "closure"),
    ):
        shortest, longest = limits[f"shortest_{name}_minutes"], limits[f"longest_{name}_minutes"]
        if not shortest <= minutes <= longest:
            raise InvalidScenarioError(
                f"The {subject} must last from {shortest} to {longest} minutes"
            )
    earliest, latest = limits["earliest_time"], limits["latest_time"]
    if first < parse_minutes(earliest) or last > parse_minutes(latest):
        raise InvalidScenarioError(
            f"The time window must lie between {earliest} and {latest}"
        )
    return times


def check_closures(
    closures: list[Closure], graph: dict[str, Any], limits: dict[str, Any]
) -> list[Closure]:
    """Return the closures in the order in which they are stored."""
    numbers = [closure.segment_id for closure in closures]
    if len(numbers) > limits["most_closed_roads"]:
        raise InvalidScenarioError(
            f"At most {limits['most_closed_roads']} road segments can be closed"
        )
    if len(set(numbers)) < len(numbers):
        raise InvalidScenarioError("A road segment is listed more than once")
    directions = list_directions(graph)
    unknown = [number for number in numbers if number not in directions]
    if unknown:
        raise InvalidScenarioError(
            f"Road segment {unknown[0]} is outside the study area or has no traffic in the "
            "simulation"
        )
    ordered = []
    for closure in sorted(closures, key=lambda closure: closure.segment_id):
        available = directions[closure.segment_id]
        if closure.direction != "both" and closure.direction not in available:
            raise InvalidScenarioError(
                f"Road segment {closure.segment_id} is a one-way road without traffic in the "
                "chosen direction"
            )
        # Closing the only direction is the same as closing the road.
        whole = closure.direction != "both" and len(available) == 1
        ordered.append(closure.model_copy(update={"direction": "both"}) if whole else closure)
    return ordered


def find_reachable(start: int, following: dict[int, list[int]], open_arcs: set[int]) -> set[int]:
    found, waiting = {start}, [start]
    while waiting:
        for arc in following.get(waiting.pop(), ()):
            if arc in open_arcs and arc not in found:
                found.add(arc)
                waiting.append(arc)
    return found


def find_main_part(open_arcs: set[int], links: Iterable[tuple[int, int]]) -> set[int]:
    """The largest part in which every road can be reached from every other."""
    following: dict[int, list[int]] = {}
    leading: dict[int, list[int]] = {}
    for start, end in links:
        following.setdefault(start, []).append(end)
        leading.setdefault(end, []).append(start)
    remaining, largest = set(open_arcs), set()
    while len(remaining) > len(largest):
        start = min(remaining)
        part = find_reachable(start, following, remaining) & find_reachable(
            start, leading, remaining
        )
        largest = max(largest, part, key=len)
        remaining -= part
    return largest


def find_isolated(closures: Iterable[Closure], graph: dict[str, Any]) -> list[int]:
    """Segments that cannot be reached or left any more, at least in one direction."""
    chosen = {closure.segment_id: closure.direction for closure in closures}

    def is_open(segment: int, backward: int) -> bool:
        direction = chosen.get(segment)
        return direction is None or direction == ("forward" if backward else "backward")

    arcs = graph["arcs"]
    open_arcs = {n for n, (segment, back, _) in enumerate(arcs) if is_open(segment, back)}
    main = find_main_part(open_arcs, graph["links"])
    return sorted({arcs[n][0] for n in open_arcs - main if arcs[n][2]})


def describe_isolated(numbers: Collection[int], roads: dict[int, asyncpg.Record]) -> str:
    length = sum(roads[number]["length_m"] for number in numbers) / 1000
    names = sorted({roads[number]["name"] for number in numbers} - {None})
    examples = f", for example {', '.join(names[:NAMED_ROADS])}" if names else ""
    count = f"{len(numbers)} other road segment{'s' if len(numbers) > 1 else ''}"
    return f"cuts off {count} with {length:.1f} km{examples}"


async def check_isolation(
    connection: asyncpg.Connection,
    network: int,
    closures: list[Closure],
    graph: dict[str, Any],
    largest_share: float,
) -> str | None:
    """Refuse closures that isolate an area, and describe the effect of smaller ones."""
    isolated = find_isolated(closures, graph)
    if not isolated:
        return None
    numbers = list(list_directions(graph))
    roads = {
        row["id"]: row for row in await connection.fetch(ROADS_QUERY, network, numbers)
    }
    total = sum(row["length_m"] for row in roads.values())
    share = sum(roads[number]["length_m"] for number in isolated) / total
    effect = describe_isolated(isolated, roads)
    if share > largest_share:
        raise InvalidScenarioError(
            f"The closure {effect}. That is {share:.0%} of the study area, and at most "
            f"{largest_share:.0%} is possible. Traffic there could neither leave nor arrive. "
            "Close fewer roads or only one direction"
        )
    return (
        f"The closure {effect}. Trips that start or end there during the closure are counted "
        "as not possible."
    )


# Scenarios


async def create_scenario(
    pool: asyncpg.Pool, settings: Settings, request: ScenarioRequest
) -> CreatedScenario:
    async with open_connection(pool, SUBJECT) as connection:
        row = await fetch_settings(connection, settings.city_name)
        content, graph = json.loads(row["settings"]), json.loads(row["graph"])
        network, version, limits = row["network_id"], row["version"], content["limits"]
        if request.level not in {level["key"] for level in content["levels"]}:
            raise InvalidScenarioError("The demand level is unknown")
        times = check_times(request, limits)
        closures = check_closures(request.closures, graph, limits)
        warning = await check_isolation(
            connection, network, closures, graph, limits["largest_isolated_share"]
        )
        stored = json.dumps([closure.model_dump() for closure in closures])
        values = (network, version, stored, *times, request.level)
        same = await connection.fetchrow(SAME_QUERY, *values)
        if same is None:
            if await connection.fetchval(WAITING_QUERY, network) >= MOST_WAITING:
                raise QueueFullError(
                    f"{MOST_WAITING} scenarios are already waiting. Try again later"
                )
            added = await connection.fetchrow(ADD_QUERY, *values, request.name)
            # Another request may have added the same scenario in the meantime.
            same = None if added else await connection.fetchrow(SAME_QUERY, *values)
    if same is not None:
        return CreatedScenario(
            scenario=read_summary(same, version), reused=True, warning=warning
        )
    try:
        await add_to_queue(settings, added["id"])
    except QUEUE_ERRORS as exc:
        logger.warning("The scenario could not be queued: %r", exc)
        async with open_connection(pool, SUBJECT) as connection:
            await connection.execute(REMOVE_QUERY, added["id"])
        raise ServiceUnavailableError(
            "The queue for simulations cannot be reached, so the scenario was not added"
        ) from exc
    return CreatedScenario(
        scenario=read_summary(added, version), reused=False, warning=warning
    )


async def list_scenarios(pool: asyncpg.Pool, settings: Settings) -> ScenarioList:
    async with open_connection(pool, SUBJECT) as connection:
        row = await fetch_settings(connection, settings.city_name)
        rows = await connection.fetch(LIST_QUERY, row["network_id"], MOST_LISTED)
    return ScenarioList(
        version=row["version"],
        worker=await read_worker(settings),
        scenarios=[read_summary(scenario, row["version"]) for scenario in rows],
    )


async def read_scenario(
    pool: asyncpg.Pool, settings: Settings, number: UUID
) -> ScenarioDetails:
    async with open_connection(pool, SUBJECT) as connection:
        row = await fetch_settings(connection, settings.city_name)
        found = await connection.fetchrow(SCENARIO_QUERY, row["network_id"], number)
        if found is None:
            raise UnknownScenarioError(number)
        segments = []
        if found["results"] is not None:
            segments = await connection.fetch(SEGMENTS_QUERY, number)
    results = None
    if found["results"] is not None:
        results = ScenarioResults(
            **json.loads(found["results"]),
            segments=[SegmentChange(**row, id=row["segment_id"]) for row in segments],
        )
    summary = {name: value for name, value in found.items() if name != "results"}
    return ScenarioDetails(
        worker=await read_worker(settings),
        scenario=read_summary(summary, row["version"]),
        results=results,
    )


async def cancel_scenario(
    pool: asyncpg.Pool, settings: Settings, number: UUID
) -> ScenarioSummary:
    alone = (await read_worker(settings)).state == "stopped"
    async with open_connection(pool, SUBJECT) as connection:
        row = await fetch_settings(connection, settings.city_name)
        network = row["network_id"]
        changed = await connection.fetchrow(CANCEL_QUERY, network, number, alone)
        if changed is None:
            if await connection.fetchrow(SCENARIO_QUERY, network, number) is None:
                raise UnknownScenarioError(number)
            raise NotCancellableError("The scenario has already ended")
    return read_summary(changed, row["version"])
