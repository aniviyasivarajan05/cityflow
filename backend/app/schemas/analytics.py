from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, Field

DayType = Literal["all", "weekday", "weekend"]

Hour = Annotated[int, Field(ge=0, le=23, description="Start of the hour, local time")]
Speed = Annotated[float | None, Field(description="Average speed in km/h")]
CongestionRate = Annotated[
    float | None,
    Field(description="Share of readings below the congestion threshold, 0 to 1"),
]
SpeedRatio = Annotated[
    float | None, Field(description="Average speed divided by the free-flow speed")
]
Coverage = Annotated[
    float, Field(description="Share of all expected readings that are analysed, 0 to 1")
]


class Dataset(BaseModel):
    """Describes the historical data behind every analytics response."""

    name: str
    label: Literal["historical", "live"]
    region: str
    time_zone: str
    first_date: date
    last_date: date
    licence: str
    licence_url: str
    source_url: str
    congestion_ratio: float = Field(
        description="Traffic is congested below this share of the free-flow speed"
    )
    free_flow_percentile: float


class Selection(BaseModel):
    start_date: date
    end_date: date
    day_type: DayType


class WorstHour(BaseModel):
    hour: Hour
    congestion_rate: float
    average_speed_kmh: float


class SpeedBin(BaseModel):
    from_kmh: int
    to_kmh: int
    share: float = Field(description="Share of analysed readings, 0 to 1")


class GroupComparison(BaseModel):
    weekday: float
    weekend: float
    difference: float = Field(description="Weekday minus weekend")
    interval: tuple[float, float] = Field(description="95% confidence interval")


class WeekdayWeekend(BaseModel):
    weekdays: int
    weekend_days: int
    speed_kmh: GroupComparison
    congestion_rate: GroupComparison


class Trend(BaseModel):
    change_per_30_days: float = Field(description="km/h")
    interval: tuple[float, float] = Field(description="95% confidence interval")


class Seasonality(BaseModel):
    daily_strength: float
    weekly_strength: float
    daily_range: float = Field(description="km/h")


class Autocorrelation(BaseModel):
    lag_hours: int
    network: float | None
    median_sensor: float | None


class Patterns(BaseModel):
    """Calculated once for the whole dataset. Filters do not change these values."""

    weekday_weekend: WeekdayWeekend | None
    trend: Trend | None
    seasonality: Seasonality | None
    autocorrelation: list[Autocorrelation]


class Summary(BaseModel):
    dataset: Dataset
    selection: Selection
    days: int = Field(description="Days in the selection")
    sensors: int = Field(description="Sensors with at least one analysed reading")
    analysed_readings: int
    average_speed_kmh: Speed
    congestion_rate: CongestionRate
    worst_hour: WorstHour | None = Field(
        description="Local hour with the highest congestion rate"
    )
    coverage: Coverage
    speed_distribution: list[SpeedBin]
    full_period: Patterns


class ProfileHour(BaseModel):
    hour: Hour
    average_speed_kmh: Speed
    congestion_rate: CongestionRate


class ProfileSeries(BaseModel):
    day_type: Literal["weekday", "weekend"]
    hours: list[ProfileHour]


class HourlyProfile(BaseModel):
    selection: Selection
    series: list[ProfileSeries]


class HeatmapCell(BaseModel):
    iso_weekday: int = Field(ge=1, le=7, description="1 for Monday to 7 for Sunday")
    hour: Hour
    average_speed_kmh: Speed
    congestion_rate: CongestionRate


class Heatmap(BaseModel):
    selection: Selection
    cells: list[HeatmapCell]


class SensorSpeed(BaseModel):
    sensor_id: str
    freeway: int
    direction: str
    latitude: float
    longitude: float
    free_flow_kmh: float | None = Field(description="Null if there is too little data")
    average_speed_kmh: Speed
    speed_ratio: SpeedRatio
    congestion_rate: CongestionRate
    coverage: Coverage


class SensorList(BaseModel):
    selection: Selection
    min_coverage: float
    total: int = Field(description="Sensors that match, before the limit")
    sensors: list[SensorSpeed]


class SensorDetail(BaseModel):
    selection: Selection
    sensor: SensorSpeed
    lanes: int
    series: list[ProfileSeries]
