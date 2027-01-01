"""Reads the stored comparison of signal plans. The simulation package loads it."""

import json
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from typing import Any

import asyncpg

from app.core.config import Settings
from app.schemas.signals import (
    AreaFigures,
    Inventory,
    PlanResult,
    PlanTiming,
    RoadChange,
    Scope,
    SignalCase,
    SignalComparison,
    SignalJunction,
    SignalOverview,
)
from app.services.analytics import open_connection
from app.services.errors import ServiceUnavailableError
from app.services.simulation import format_minute

NOT_LOADED = "The comparison of signals has not been loaded"
ORDER = "array_position(ARRAY['default', 'fixed', 'actuated', 'max_pressure'], plan)"
PROBLEMS = ("teleported", "gridlock_minutes")

STUDY_QUERY = """
SELECT s.*, n.sha256 <> s.network_sha256 OR r.version IS DISTINCT FROM s.simulation_version
    AS outdated
FROM simulation.signal_studies s
JOIN network.networks n ON n.id = s.network_id
LEFT JOIN simulation.runs r ON r.network_id = n.id AND r.network_sha256 = n.sha256
WHERE n.city = $1
"""
JUNCTIONS_QUERY = """
SELECT *, ST_X(location) AS longitude, ST_Y(location) AS latitude
FROM simulation.signal_junctions WHERE study_id = $1 ORDER BY position
"""
PLANS_QUERY = f"""
SELECT p.* FROM simulation.signal_plans p
JOIN simulation.signal_junctions j ON j.study_id = p.study_id AND j.key = p.junction_key
WHERE p.study_id = $1 AND p.case_key = $2 AND (j.kind = 'hypothetical') = ($3 = 'hypothetical')
ORDER BY j.position, {ORDER}
"""
AREA_QUERY = f"""
SELECT * FROM simulation.signal_area_results
WHERE study_id = $1 AND case_key = $2 AND scope = $3 ORDER BY {ORDER}
"""
APPROACHES_QUERY = """
SELECT a.* FROM simulation.signal_approach_results a
JOIN simulation.signal_junctions j ON j.study_id = a.study_id AND j.key = a.junction_key
WHERE a.study_id = $1 AND a.case_key = $2
    AND (j.kind = 'hypothetical') = ($3 = 'hypothetical')
ORDER BY j.position, a.approach
"""
ROADS_QUERY = """
SELECT id, name FROM network.segments WHERE network_id = $1 AND id = ANY($2::bigint[])
"""


class UnknownCaseError(Exception):
    """There are no results for this case. The message names the valid ones."""


@asynccontextmanager
async def open_study(
    pool: asyncpg.Pool, city: str
) -> AsyncIterator[tuple[asyncpg.Connection, asyncpg.Record]]:
    # All queries see the same results, even if they are replaced in the meantime.
    async with (
        open_connection(pool, "Signals") as connection,
        connection.transaction(isolation="repeatable_read", readonly=True),
    ):
        try:
            study = await connection.fetchrow(STUDY_QUERY, city)
        except (asyncpg.UndefinedTableError, asyncpg.InvalidSchemaNameError):
            study = None
        if study is None:
            raise ServiceUnavailableError(NOT_LOADED)
        yield connection, study


def read_cases(details: Mapping[str, Any]) -> list[SignalCase]:
    return [
        SignalCase(
            **{name: case[name] for name in ("key", "label", "description")},
            start=format_minute(case["start_minute"]),
            end=format_minute(case["end_minute"]),
        )
        for case in details["cases"]
    ]


async def read_overview(pool: asyncpg.Pool, settings: Settings) -> SignalOverview:
    async with open_study(pool, settings.city_name) as (connection, study):
        junctions = await connection.fetch(JUNCTIONS_QUERY, study["id"])
    details = json.loads(study["details"])
    return SignalOverview(
        version=study["version"],
        program=study["program"],
        outdated=study["outdated"],
        generated_at=study["generated_at"],
        inventory=Inventory(**details["inventory"]),
        junctions=[
            SignalJunction(
                **{
                    name: row[name]
                    for name in SignalJunction.model_fields
                    if name != "approaches"
                },
                approaches=json.loads(row["approaches"]),
            )
            for row in junctions
        ],
        cases=read_cases(details),
        **{
            name: details[name]
            for name in ("rules", "design", "tuning_seeds", "comparison_seeds", "need_detectors")
        },
        chosen=details["tuning"]["chosen"],
        tested=details["tuning"]["tested"],
        simulation_minutes=round(sum(details["minutes"].values()), 1),
    )


def read_timing(row: asyncpg.Record) -> PlanTiming:
    greens = json.loads(row["greens"])
    return PlanTiming(
        **json.loads(row["timing"]),
        junction=row["junction_key"],
        plan=row["plan"],
        greens=greens["phases"],
        example=greens["example"],
    )


async def read_comparison(
    pool: asyncpg.Pool, settings: Settings, case: str, scope: Scope
) -> SignalComparison:
    async with open_study(pool, settings.city_name) as (connection, study):
        known = [row["key"] for row in json.loads(study["details"])["cases"]]
        if case not in known:
            raise UnknownCaseError(f"The case must be one of: {', '.join(known)}")
        keys = (study["id"], case, scope)
        timings = await connection.fetch(PLANS_QUERY, *keys)
        areas = await connection.fetch(AREA_QUERY, *keys)
        approaches = await connection.fetch(APPROACHES_QUERY, *keys)
        contents = {row["plan"]: json.loads(row["results"]) for row in areas}
        numbers = {
            number
            for content in contents.values()
            for name in ("gained", "lost")
            for number in content["area"][name]
        }
        rows = await connection.fetch(ROADS_QUERY, study["network_id"], sorted(numbers))
    # Roads can be missing if the network has changed since.
    names = {row["id"]: row["name"] for row in rows}

    def read_plan(row: asyncpg.Record) -> PlanResult:
        content = contents[row["plan"]]
        area, figures = content["area"], content["area"]["figures"]
        return PlanResult(
            plan=row["plan"],
            verdict=row["verdict"],
            area=AreaFigures(**figures, **{n: figures["problems"][n] for n in PROBLEMS}),
            against=content["against"],
            seeds=content["seeds"],
            longer_queues=area["longer_queues"],
            gained=[RoadChange(id=n, name=names.get(n)) for n in area["gained"]],
            lost=[RoadChange(id=n, name=names.get(n)) for n in area["lost"]],
            approaches=[
                {
                    "junction": found["junction_key"],
                    "approach": found["approach"],
                    **json.loads(found["results"]),
                }
                for found in approaches
                if found["plan"] == row["plan"]
            ],
        )

    return SignalComparison(
        version=study["version"],
        outdated=study["outdated"],
        case=case,
        scope=scope,
        timings=[read_timing(row) for row in timings],
        plans=[read_plan(row) for row in areas],
    )
