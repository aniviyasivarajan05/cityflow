from pydantic import AwareDatetime, BaseModel


class DataSource(BaseModel):
    name: str
    url: str


class LiveData(BaseModel):
    updated_at: AwareDatetime
    source: DataSource


class CurrentWeather(LiveData):
    """Measurements are null when the provider has no value for the location."""

    temperature_c: float | None
    rain_mm: float | None
    rain_interval_minutes: int
    wind_speed_kmh: float | None
    visibility_m: float | None


class CurrentAirQuality(LiveData):
    """Measurements are null when the provider has no value for the location."""

    pm2_5: float | None
    pm10: float | None
    us_aqi: float | None


class WeatherHour(BaseModel):
    time: AwareDatetime
    temperature_c: float | None
    # Total for the hour that ends at `time`.
    rain_mm: float | None


class HourlyWeather(LiveData):
    """`updated_at` is the time the forecast was retrieved."""

    hours: list[WeatherHour]


class AirQualityHour(BaseModel):
    time: AwareDatetime
    pm2_5: float | None
    pm10: float | None


class HourlyAirQuality(LiveData):
    """`updated_at` is the time the forecast was retrieved."""

    # True when values were interpolated because local hours fall between UTC hours.
    interpolated: bool
    hours: list[AirQualityHour]
