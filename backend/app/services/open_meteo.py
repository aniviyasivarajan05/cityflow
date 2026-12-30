import asyncio
import logging
from datetime import UTC, datetime
from typing import Self

import httpx2
from pydantic import BaseModel, ValidationError, model_validator

from app.core.config import Settings
from app.schemas.live_data import (
    AirQualityHour,
    CurrentAirQuality,
    CurrentWeather,
    DataSource,
    HourlyAirQuality,
    HourlyWeather,
    WeatherHour,
)

logger = logging.getLogger(__name__)

SOURCE = DataSource(name="Open-Meteo", url="https://open-meteo.com/")
FORECAST_HOURS = 24


class ProviderError(Exception):
    """The message is returned to API clients."""


class WeatherValues(BaseModel):
    time: datetime
    interval: int
    temperature_2m: float | None
    rain: float | None
    wind_speed_10m: float | None
    visibility: float | None


class WeatherPayload(BaseModel):
    current: WeatherValues


class AirQualityValues(BaseModel):
    time: datetime
    pm2_5: float | None
    pm10: float | None
    us_aqi: float | None


class AirQualityPayload(BaseModel):
    current: AirQualityValues


class HourlyValues(BaseModel):
    """Open-Meteo returns one parallel list per variable."""

    time: list[datetime]

    @model_validator(mode="after")
    def check_lengths(self) -> Self:
        lengths = {len(getattr(self, name)) for name in type(self).model_fields}
        if lengths != {FORECAST_HOURS}:
            raise ValueError(f"expected {FORECAST_HOURS} values per variable")
        return self


class HourlyWeatherValues(HourlyValues):
    temperature_2m: list[float | None]
    rain: list[float | None]


class HourlyWeatherPayload(BaseModel):
    hourly: HourlyWeatherValues


class HourlyAirQualityValues(HourlyValues):
    pm2_5: list[float | None]
    pm10: list[float | None]


class HourlyAirQualityPayload(BaseModel):
    hourly: HourlyAirQualityValues


async def fetch_payload[T: BaseModel](
    client: httpx2.AsyncClient,
    settings: Settings,
    url: str,
    payload_type: type[T],
    query: dict[str, str | int],
) -> T:
    params = {
        "latitude": settings.city_latitude,
        "longitude": settings.city_longitude,
        "timezone": "UTC",
        **query,
    }
    try:
        # The client's own timeout applies per network operation, not to the whole call.
        async with asyncio.timeout(settings.open_meteo_timeout_seconds):
            response = await client.get(url, params=params)
        response.raise_for_status()
        return payload_type.model_validate_json(response.content)
    except (TimeoutError, httpx2.HTTPError, ValidationError) as exc:
        logger.warning("Open-Meteo request to %s failed: %r", url, exc)
        raise ProviderError("The data provider is temporarily unavailable") from exc


async def fetch_weather(
    client: httpx2.AsyncClient, settings: Settings
) -> CurrentWeather:
    payload = await fetch_payload(
        client,
        settings,
        f"{settings.open_meteo_weather_base_url}/v1/forecast",
        WeatherPayload,
        {"current": "temperature_2m,rain,wind_speed_10m,visibility"},
    )
    current = payload.current
    return CurrentWeather(
        # Open-Meteo omits the offset from its timestamps; the request asks for UTC.
        updated_at=current.time.replace(tzinfo=UTC),
        source=SOURCE,
        temperature_c=current.temperature_2m,
        rain_mm=current.rain,
        rain_interval_minutes=current.interval // 60,
        wind_speed_kmh=current.wind_speed_10m,
        visibility_m=current.visibility,
    )


async def fetch_air_quality(
    client: httpx2.AsyncClient, settings: Settings
) -> CurrentAirQuality:
    payload = await fetch_payload(
        client,
        settings,
        f"{settings.open_meteo_air_quality_base_url}/v1/air-quality",
        AirQualityPayload,
        {"current": "pm2_5,pm10,us_aqi"},
    )
    current = payload.current
    return CurrentAirQuality(
        updated_at=current.time.replace(tzinfo=UTC),
        source=SOURCE,
        pm2_5=current.pm2_5,
        pm10=current.pm10,
        us_aqi=current.us_aqi,
    )


async def fetch_hourly_weather(
    client: httpx2.AsyncClient, settings: Settings
) -> HourlyWeather:
    payload = await fetch_payload(
        client,
        settings,
        f"{settings.open_meteo_weather_base_url}/v1/forecast",
        HourlyWeatherPayload,
        {"hourly": "temperature_2m,rain", "forecast_hours": FORECAST_HOURS},
    )
    values = payload.hourly
    return HourlyWeather(
        updated_at=datetime.now(UTC),
        source=SOURCE,
        hours=[
            WeatherHour(
                time=time.replace(tzinfo=UTC), temperature_c=temperature, rain_mm=rain
            )
            for time, temperature, rain in zip(
                values.time, values.temperature_2m, values.rain, strict=True
            )
        ],
    )


async def fetch_hourly_air_quality(
    client: httpx2.AsyncClient, settings: Settings
) -> HourlyAirQuality:
    payload = await fetch_payload(
        client,
        settings,
        f"{settings.open_meteo_air_quality_base_url}/v1/air-quality",
        HourlyAirQualityPayload,
        {"hourly": "pm2_5,pm10", "forecast_hours": FORECAST_HOURS},
    )
    values = payload.hourly
    return HourlyAirQuality(
        updated_at=datetime.now(UTC),
        source=SOURCE,
        hours=[
            AirQualityHour(time=time.replace(tzinfo=UTC), pm2_5=pm2_5, pm10=pm10)
            for time, pm2_5, pm10 in zip(
                values.time, values.pm2_5, values.pm10, strict=True
            )
        ],
    )
