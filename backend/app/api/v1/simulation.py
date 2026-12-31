from collections.abc import Awaitable, Callable
from typing import Annotated

import asyncpg
from fastapi import APIRouter, HTTPException, Path, Query
from pydantic import BaseModel

from app.api.dependencies import DatabaseDep, SettingsDep
from app.core.config import Settings
from app.schemas.error import ErrorResponse
from app.schemas.simulation import (
    NetworkState,
    SegmentDay,
    SimulatedRoads,
    SimulationInfo,
)
from app.services import simulation
from app.services.cache import get_or_load
from app.services.simulation import NoResultsError, UnknownTimeError

# Part of every cache key. Raise it when a response changes, so old entries are ignored.
CACHE_VERSION = 2
LARGEST_ID = 2**63 - 1

router = APIRouter(
    prefix="/simulation",
    tags=["simulated traffic"],
    responses={
        422: {"model": ErrorResponse, "description": "A parameter is not valid"},
        503: {
            "model": ErrorResponse,
            "description": "The database is unavailable or holds no simulated traffic",
        },
    },
)


async def get_cached[T: BaseModel](
    settings: Settings,
    pool: asyncpg.Pool,
    name: str,
    model: type[T],
    load: Callable[[], Awaitable[T]],
) -> T:
    # Entries of replaced results are never used again.
    version = await simulation.find_version(pool, settings)
    key = f"cityflow:simulation:{CACHE_VERSION}:{settings.city_name}:{version}:{name}"
    seconds = settings.analytics_cache_seconds
    return await get_or_load(settings, key, seconds, model, load)


@router.get("/info")
async def read_info(settings: SettingsDep, database: DatabaseDep) -> SimulationInfo:
    """Study area, assumptions, repetitions and problems of the simulated weekday.

    The traffic is simulated from assumptions and was not measured.
    """
    return await get_cached(
        settings,
        database,
        "info",
        SimulationInfo,
        lambda: simulation.read_info(database, settings),
    )


@router.get("/roads")
async def read_roads(settings: SettingsDep, database: DatabaseDep) -> SimulatedRoads:
    """Shapes and free-flow speeds of the road segments in the study area."""
    return await get_cached(
        settings,
        database,
        "roads",
        SimulatedRoads,
        lambda: simulation.read_roads(database, settings),
    )


@router.get("/network")
async def read_network(
    settings: SettingsDep,
    database: DatabaseDep,
    time: Annotated[
        str,
        Query(
            pattern=r"^([01]\d|2[0-3]):[0-5]\d$",
            description="Start of a 15-minute interval as HH:MM, local time",
            examples=["09:00"],
        ),
    ],
) -> NetworkState:
    """Simulated traffic on every road segment in one interval, and the slowest roads."""
    try:
        return await get_cached(
            settings,
            database,
            f"network:{time}",
            NetworkState,
            lambda: simulation.read_network(database, settings, time),
        )
    except UnknownTimeError as exc:
        raise HTTPException(422, str(exc)) from None


@router.get(
    "/segments/{segment_id}",
    responses={
        404: {"model": ErrorResponse, "description": "The segment is not in the study area"}
    },
)
async def read_segment(
    settings: SettingsDep,
    database: DatabaseDep,
    segment_id: Annotated[int, Path(ge=1, le=LARGEST_ID)],
) -> SegmentDay:
    """The simulated day of one road segment, with the spread between the seeds."""
    try:
        return await simulation.read_segment(database, settings, segment_id)
    except NoResultsError:
        raise HTTPException(
            404, f"There is no simulated traffic for road segment {segment_id}"
        ) from None
