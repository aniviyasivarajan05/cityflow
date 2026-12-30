import asyncio
import logging
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from typing import Self
from zoneinfo import ZoneInfo

import httpx2
from pydantic import BaseModel, ValidationError, ValidationInfo, model_validator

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
HOUR = timedelta(hours=1)
QUARTER_HOUR = timedelta(minutes=15)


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


class SeriesValues(BaseModel):
    """Open-Meteo returns one parallel list per variable."""

    time: list[datetime]

    @model_validator(mode="after")
    def check_series(self, info: ValidationInfo) -> Self:
        if [time.replace(tzinfo=UTC) for time in self.time] != info.context:
            raise ValueError("times differ from the requested times")
        lengths = {len(getattr(self, name)) for name in type(self).model_fields}
        if len(lengths) != 1:
            raise ValueError("variables differ in length")
        return self


class QuarterHourWeatherValues(SeriesValues):
    temperature_2m: list[float | None]
    rain: list[float | None]


class QuarterHourWeatherPayload(BaseModel):
    minutely_15: QuarterHourWeatherValues


class HourlyAirQualityValues(SeriesValues):
    pm2_5: list[float | None]
    pm10: list[float | None]


class HourlyAirQualityPayload(BaseModel):
    hourly: HourlyAirQualityValues


async def fetch_payload[T: BaseModel](
    client: httpx2.AsyncClient,
    settings: Settings,
    url: str,
    payload_type: type[T],
    query: dict[str, str],
    expected_times: list[datetime] | None = None,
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
        return payload_type.model_validate_json(
            response.content, context=expected_times
        )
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


def get_local_hours(settings: Settings) -> list[datetime]:
    """Return the current and following hours on the city's clock, in UTC."""
    now = datetime.now(ZoneInfo(settings.city_timezone))
    start = now.replace(minute=0, second=0, microsecond=0).astimezone(UTC)
    return [start + index * HOUR for index in range(FORECAST_HOURS)]


def get_times(start: datetime, end: datetime, step: timedelta) -> list[datetime]:
    return [start + index * step for index in range((end - start) // step + 1)]


def format_time(time: datetime) -> str:
    return time.strftime("%Y-%m-%dT%H:%M")


def add_up(values: list[float | None]) -> float | None:
    known = [value for value in values if value is not None]
    return round(sum(known), 1) if len(known) == len(values) else None


def interpolate(
    before: float | None, after: float | None, fraction: float
) -> float | None:
    if before is None or after is None:
        return None
    return round(before + (after - before) * fraction, 1)


# Open-Meteo's hourly series follows whole UTC hours. In zones with a half-hour or
# quarter-hour offset it only relabels those values as local hours, which shifts them
# by up to 45 minutes. The functions below request UTC times that match local hours.


async def fetch_hourly_weather(
    client: httpx2.AsyncClient, settings: Settings
) -> HourlyWeather:
    hours = get_local_hours(settings)
    # Starts early enough to total the rain of the four quarters ending at each hour.
    times = get_times(hours[0] - 3 * QUARTER_HOUR, hours[-1], QUARTER_HOUR)
    payload = await fetch_payload(
        client,
        settings,
        f"{settings.open_meteo_weather_base_url}/v1/forecast",
        QuarterHourWeatherPayload,
        {
            "minutely_15": "temperature_2m,rain",
            "start_minutely_15": format_time(times[0]),
            "end_minutely_15": format_time(times[-1]),
        },
        times,
    )
    values = payload.minutely_15
    return HourlyWeather(
        updated_at=datetime.now(UTC),
        source=SOURCE,
        hours=[
            WeatherHour(
                time=time,
                temperature_c=values.temperature_2m[4 * index + 3],
                rain_mm=add_up(values.rain[4 * index : 4 * index + 4]),
            )
            for index, time in enumerate(hours)
        ],
    )


async def fetch_hourly_air_quality(
    client: httpx2.AsyncClient, settings: Settings
) -> HourlyAirQuality:
    hours = get_local_hours(settings)
    offset = timedelta(minutes=hours[0].minute)
    fraction = offset / HOUR
    start = hours[0] - offset
    # Interpolation needs one more value, after the last local hour.
    end = start + (FORECAST_HOURS if fraction else FORECAST_HOURS - 1) * HOUR
    times = get_times(start, end, HOUR)
    payload = await fetch_payload(
        client,
        settings,
        f"{settings.open_meteo_air_quality_base_url}/v1/air-quality",
        HourlyAirQualityPayload,
        {
            "hourly": "pm2_5,pm10",
            "start_hour": format_time(times[0]),
            "end_hour": format_time(times[-1]),
        },
        times,
    )

    def at_local_hours(values: list[float | None]) -> list[float | None]:
        if not fraction:
            return values
        return [
            interpolate(before, after, fraction) for before, after in pairwise(values)
        ]

    return HourlyAirQuality(
        updated_at=datetime.now(UTC),
        source=SOURCE,
        interpolated=bool(fraction),
        hours=[
            AirQualityHour(time=time, pm2_5=pm2_5, pm10=pm10)
            for time, pm2_5, pm10 in zip(
                hours,
                at_local_hours(payload.hourly.pm2_5),
                at_local_hours(payload.hourly.pm10),
                strict=True,
            )
        ],
    )
