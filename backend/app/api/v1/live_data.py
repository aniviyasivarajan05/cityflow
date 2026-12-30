from fastapi import APIRouter

from app.api.dependencies import HttpClientDep, SettingsDep
from app.schemas.error import ErrorResponse
from app.schemas.live_data import (
    CurrentAirQuality,
    CurrentWeather,
    HourlyAirQuality,
    HourlyWeather,
)
from app.services.cache import get_or_fetch
from app.services.open_meteo import (
    fetch_air_quality,
    fetch_hourly_air_quality,
    fetch_hourly_weather,
    fetch_weather,
)

router = APIRouter(
    tags=["live data"],
    responses={
        503: {"model": ErrorResponse, "description": "The data provider is unavailable"}
    },
)


@router.get("/weather/current")
async def read_current_weather(
    settings: SettingsDep, client: HttpClientDep
) -> CurrentWeather:
    return await get_or_fetch(
        settings, "weather", CurrentWeather, lambda: fetch_weather(client, settings)
    )


@router.get("/air-quality/current")
async def read_current_air_quality(
    settings: SettingsDep, client: HttpClientDep
) -> CurrentAirQuality:
    return await get_or_fetch(
        settings,
        "air-quality",
        CurrentAirQuality,
        lambda: fetch_air_quality(client, settings),
    )


@router.get("/weather/hourly")
async def read_hourly_weather(
    settings: SettingsDep, client: HttpClientDep
) -> HourlyWeather:
    return await get_or_fetch(
        settings,
        "weather-hourly",
        HourlyWeather,
        lambda: fetch_hourly_weather(client, settings),
    )


@router.get("/air-quality/hourly")
async def read_hourly_air_quality(
    settings: SettingsDep, client: HttpClientDep
) -> HourlyAirQuality:
    return await get_or_fetch(
        settings,
        "air-quality-hourly",
        HourlyAirQuality,
        lambda: fetch_hourly_air_quality(client, settings),
    )
