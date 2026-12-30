from collections.abc import Awaitable, Callable
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel

from app.api.dependencies import DatabaseDep, SettingsDep
from app.core.config import Settings
from app.schemas.analytics import (
    DayType,
    Heatmap,
    HourlyProfile,
    SensorDetail,
    SensorList,
    Summary,
)
from app.schemas.error import ErrorResponse
from app.services import analytics
from app.services.analytics import Filters, NoDataForDatesError, SensorNotFoundError
from app.services.cache import get_or_load

# Part of every cache key. Raise it when a response changes, so old entries are ignored.
CACHE_VERSION = 1

router = APIRouter(
    prefix="/analytics",
    tags=["traffic analytics"],
    responses={
        422: {"model": ErrorResponse, "description": "A parameter is not valid"},
        503: {"model": ErrorResponse, "description": "The database is unavailable"},
    },
)


def read_filters(
    start_date: Annotated[
        date | None, Query(description="First local date. Default: start of the data")
    ] = None,
    end_date: Annotated[
        date | None, Query(description="Last local date. Default: end of the data")
    ] = None,
    day_type: Annotated[
        DayType, Query(description="Weekdays are Monday to Friday, holidays included")
    ] = "all",
) -> Filters:
    if start_date and end_date and start_date > end_date:
        raise HTTPException(422, "start_date must not be after end_date")
    return Filters(start_date, end_date, day_type)


FiltersDep = Annotated[Filters, Depends(read_filters)]


async def get_cached[T: BaseModel](
    settings: Settings,
    name: str,
    filters: Filters,
    model: type[T],
    load: Callable[[], Awaitable[T]],
) -> T:
    period = f"{filters.start_date}:{filters.end_date}:{filters.day_type}"
    key = f"cityflow:analytics:{CACHE_VERSION}:{name}:{period}"
    try:
        return await get_or_load(
            settings, key, settings.analytics_cache_seconds, model, load
        )
    except NoDataForDatesError as exc:
        raise HTTPException(422, str(exc)) from None


@router.get("/summary")
async def read_summary(
    settings: SettingsDep, database: DatabaseDep, filters: FiltersDep
) -> Summary:
    """Key figures and speed distribution, with patterns of the whole period."""
    return await get_cached(
        settings,
        "summary",
        filters,
        Summary,
        lambda: analytics.read_summary(database, filters),
    )


@router.get("/hourly-profile")
async def read_hourly_profile(
    settings: SettingsDep, database: DatabaseDep, filters: FiltersDep
) -> HourlyProfile:
    """Average speed and congestion rate by local hour, for weekdays and weekends."""
    return await get_cached(
        settings,
        "hourly-profile",
        filters,
        HourlyProfile,
        lambda: analytics.read_hourly_profile(database, filters),
    )


@router.get("/heatmap")
async def read_heatmap(
    settings: SettingsDep, database: DatabaseDep, filters: FiltersDep
) -> Heatmap:
    """Average speed and congestion rate by weekday and local hour."""
    return await get_cached(
        settings,
        "heatmap",
        filters,
        Heatmap,
        lambda: analytics.read_heatmap(database, filters),
    )


@router.get("/sensors")
async def read_sensors(
    settings: SettingsDep,
    database: DatabaseDep,
    filters: FiltersDep,
    min_coverage: Annotated[
        float, Query(ge=0, le=1, description="Leaves out sensors with less data")
    ] = 0.8,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> SensorList:
    """Sensors with their average speed, most congested first."""
    return await get_cached(
        settings,
        f"sensors:{min_coverage}:{limit}",
        filters,
        SensorList,
        lambda: analytics.read_sensors(database, filters, min_coverage, limit),
    )


@router.get(
    "/sensors/{sensor_id}",
    responses={404: {"model": ErrorResponse, "description": "Unknown sensor"}},
)
async def read_sensor(
    settings: SettingsDep,
    database: DatabaseDep,
    filters: FiltersDep,
    sensor_id: Annotated[str, Path(pattern=r"^[0-9]{1,10}$")],
) -> SensorDetail:
    """One sensor with its hourly profile."""
    try:
        return await get_cached(
            settings,
            f"sensor:{sensor_id}",
            filters,
            SensorDetail,
            lambda: analytics.read_sensor(database, filters, sensor_id),
        )
    except SensorNotFoundError:
        raise HTTPException(404, f"There is no sensor {sensor_id}") from None
