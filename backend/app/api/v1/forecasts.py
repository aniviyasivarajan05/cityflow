from collections.abc import Awaitable, Callable
from datetime import UTC
from enum import IntEnum
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query
from pydantic import AwareDatetime, BaseModel

from app.api.dependencies import DatabaseDep, SettingsDep
from app.core.config import Settings
from app.schemas.error import ErrorResponse
from app.schemas.forecasts import (
    Accuracy,
    AvailableTimes,
    LevelAccuracy,
    ModelComparison,
    ModelInformation,
    NetworkSnapshot,
    SensorForecasts,
)
from app.services import forecasts
from app.services.analytics import SensorNotFoundError
from app.services.cache import get_or_load
from app.services.forecasts import TimeNotFoundError

# Part of every cache key. Raise it when a response changes, so old entries are ignored.
CACHE_VERSION = 2

router = APIRouter(
    prefix="/forecasts",
    tags=["speed forecasts"],
    responses={
        422: {"model": ErrorResponse, "description": "A parameter is not valid"},
        503: {
            "model": ErrorResponse,
            "description": "The database is unavailable or holds no forecasts",
        },
    },
)
NOT_FOUND = {404: {"model": ErrorResponse, "description": "Unknown time or sensor"}}


class Horizon(IntEnum):
    MINUTES_15 = 15
    MINUTES_30 = 30
    MINUTES_60 = 60
    MINUTES_120 = 120


IssuedAt = Annotated[
    AwareDatetime,
    Query(
        description="Time at which the forecast was made, with a time zone. "
        "One of the times from /forecasts/times",
        examples=["2017-06-14T00:00:00Z"],
    ),
]


async def get_cached[T: BaseModel](
    settings: Settings, name: str, model: type[T], load: Callable[[], Awaitable[T]]
) -> T:
    key = f"cityflow:forecasts:{CACHE_VERSION}:{name}"
    try:
        return await get_or_load(
            settings, key, settings.analytics_cache_seconds, model, load
        )
    except TimeNotFoundError as exc:
        raise HTTPException(404, str(exc)) from None


@router.get("/model")
async def read_model(settings: SettingsDep, database: DatabaseDep) -> ModelInformation:
    """Version, scope, training data and main factors of the forecasting model."""
    return await get_cached(
        settings, "model", ModelInformation, lambda: forecasts.read_model(database)
    )


@router.get("/times")
async def read_times(settings: SettingsDep, database: DatabaseDep) -> AvailableTimes:
    """All past times for which forecasts are stored."""
    return await get_cached(
        settings, "times", AvailableTimes, lambda: forecasts.read_times(database)
    )


@router.get("/network", responses=NOT_FOUND)
async def read_network(
    settings: SettingsDep,
    database: DatabaseDep,
    issued_at: IssuedAt,
    horizon: Annotated[Horizon, Query(description="Minutes ahead")] = (
        Horizon.MINUTES_30
    ),
    limit: Annotated[int, Query(ge=1, le=500)] = 500,
) -> NetworkSnapshot:
    """Forecast speeds of all sensors, slowest compared with free flow first."""
    time = issued_at.astimezone(UTC)
    return await get_cached(
        settings,
        f"network:{time.isoformat()}:{horizon.value}:{limit}",
        NetworkSnapshot,
        lambda: forecasts.read_network(database, time, horizon.value, limit),
    )


@router.get("/sensors/{sensor_id}", responses=NOT_FOUND)
async def read_sensor(
    settings: SettingsDep,
    database: DatabaseDep,
    sensor_id: Annotated[str, Path(pattern=r"^[0-9]{1,10}$")],
    issued_at: IssuedAt,
) -> SensorForecasts:
    """One sensor: speeds before the forecast, all horizons and what happened later."""
    time = issued_at.astimezone(UTC)
    try:
        return await get_cached(
            settings,
            f"sensor:{sensor_id}:{time.isoformat()}",
            SensorForecasts,
            lambda: forecasts.read_sensor(database, sensor_id, time),
        )
    except SensorNotFoundError:
        raise HTTPException(404, f"There is no sensor {sensor_id}") from None


@router.get("/accuracy")
async def read_accuracy(settings: SettingsDep, database: DatabaseDep) -> Accuracy:
    """Errors of every model and baseline on the whole test period, by horizon."""
    return await get_cached(
        settings, "accuracy", Accuracy, lambda: forecasts.read_accuracy(database)
    )


@router.get("/levels")
async def read_levels(settings: SettingsDep, database: DatabaseDep) -> LevelAccuracy:
    """Observed against forecast congestion levels on the whole test period, by horizon."""
    return await get_cached(
        settings, "levels", LevelAccuracy, lambda: forecasts.read_levels(database)
    )


@router.get("/comparison")
async def read_comparison(
    settings: SettingsDep, database: DatabaseDep
) -> ModelComparison:
    """Every model, including neural networks, on the same targets of the test period."""
    return await get_cached(
        settings,
        "comparison",
        ModelComparison,
        lambda: forecasts.read_comparison(database),
    )
