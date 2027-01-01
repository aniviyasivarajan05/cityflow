from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.levels import LevelKey

Minutes = Annotated[int, Field(description="Minutes between issue and target time")]
Observed = Annotated[
    float | None,
    Field(
        description="Observed speed in km/h. Null if the reading is missing, filled, "
        "invalid or duplicated"
    ),
]
Share = Annotated[float, Field(description="Share from 0 to 1")]


class Response(BaseModel):
    # Field names such as `model_version` are safe here, as no Pydantic name clashes.
    model_config = ConfigDict(protected_namespaces=())


class Factor(BaseModel):
    feature: str
    label: str
    importance_kmh: float = Field(
        description="Average size of the effect on the forecast"
    )


class Factors(BaseModel):
    """Importance of the inputs from SHAP values, or from exchanging inputs."""

    all: list[Factor]
    congested: list[Factor]


class DataSource(BaseModel):
    name: str
    label: Literal["historical", "live"]
    region: str
    time_zone: str
    licence: str
    licence_url: str
    source_url: str


class ModelInformation(Response):
    model_name: str
    model_version: str
    model_type: str
    data_version: str
    scope: str
    source: DataSource
    training_period: tuple[date, date] = Field(description="Local dates")
    test_period: tuple[date, date] = Field(description="Local dates")
    sensors: int
    features: int
    horizons_minutes: list[int]
    interval_level: float = Field(
        description="Share of speeds that the intervals are meant to contain"
    )
    congestion_ratio: float = Field(
        description="Traffic is congested below this share of the free-flow speed"
    )
    factors: Factors
    factor_method: Literal["shap", "exchange"] = Field(
        description="SHAP values, or the movement of the forecast when inputs are "
        "exchanged between windows"
    )


class AvailableTimes(BaseModel):
    time_zone: str
    interval_minutes: int
    default_issued_at: datetime
    horizons_minutes: list[int]
    issued_at: list[datetime] = Field(description="Issue times in order, in UTC")


class SensorForecast(BaseModel):
    sensor_id: str
    freeway: int
    direction: str
    latitude: float
    longitude: float
    free_flow_kmh: float = Field(description="From the training period only")
    latest_kmh: float | None = Field(
        description="Latest usable speed of the hour before the forecast"
    )
    speed_kmh: float
    lower_kmh: float
    upper_kmh: float
    speed_ratio: float = Field(description="Forecast divided by free-flow speed")
    observed_kmh: Observed


class SnapshotSummary(BaseModel):
    average_speed_kmh: float
    average_latest_kmh: float | None = Field(
        description="Average of the latest usable speeds, before the forecast"
    )
    congested_sensors: int = Field(description="Sensors forecast to be congested")
    compared_sensors: int = Field(description="Sensors with an observed speed")
    observed_congested_sensors: int
    mean_absolute_error_kmh: float | None = Field(
        description="Error of this forecast. Null without observed speeds"
    )


class NetworkSnapshot(BaseModel):
    issued_at: datetime
    target_at: datetime
    horizon_minutes: Minutes
    time_zone: str
    summary: SnapshotSummary
    total: int = Field(description="Sensors with a forecast, before the limit")
    sensors: list[SensorForecast] = Field(
        description="Slowest compared with free flow first"
    )


class Reading(BaseModel):
    time: datetime
    speed_kmh: Observed


class HorizonForecast(BaseModel):
    horizon_minutes: Minutes
    target_at: datetime
    speed_kmh: float
    lower_kmh: float
    upper_kmh: float
    observed_kmh: Observed


class SensorForecasts(BaseModel):
    sensor_id: str
    freeway: int
    direction: str
    lanes: int
    free_flow_kmh: float | None = Field(description="Null if the sensor has no forecasts")
    issued_at: datetime
    time_zone: str
    recent: list[Reading] = Field(description="Known when the forecast was made")
    forecasts: list[HorizonForecast] = Field(
        description="Empty if the last hour had no usable reading"
    )
    afterwards: list[Reading] = Field(
        description="Observed after the forecast was made and not used by it"
    )


class ModelError(BaseModel):
    horizon_minutes: Minutes
    windows: int = Field(description="Forecasts compared with observed speeds")
    mae_kmh: float = Field(description="Mean absolute error")
    rmse_kmh: float = Field(description="Root mean squared error")
    mape_percent: float = Field(description="Mean absolute percentage error")


class ModelAccuracy(BaseModel):
    name: str
    label: str
    role: Literal["selected", "baseline", "alternative"]
    horizons: list[ModelError]


class HorizonSummary(BaseModel):
    """The selected model against the baseline that was best on validation data."""

    horizon_minutes: Minutes
    baseline: str
    improvement_percent: float
    improvement_interval: tuple[float, float] = Field(
        description="95% confidence interval, from resampling whole days"
    )
    coverage: Share = Field(description="Share of speeds inside the prediction interval")
    interval_width_kmh: float


class SegmentAccuracy(BaseModel):
    models: list[ModelAccuracy]
    selected: list[HorizonSummary]


class SensorErrors(BaseModel):
    """Spread of the mean absolute error of the selected model over the sensors."""

    horizon_minutes: Minutes
    median_kmh: float
    highest_kmh: float
    highest_sensor_id: str


class Accuracy(Response):
    model_version: str
    data_version: str
    interval_level: float
    all: SegmentAccuracy
    congested: SegmentAccuracy
    weekday_peak: SegmentAccuracy
    sensor_errors: list[SensorErrors]


class CongestionLevel(BaseModel):
    key: LevelKey
    label: str
    from_ratio: float = Field(description="Start of the level as a share of free flow")


class LevelScores(BaseModel):
    recall: dict[LevelKey, float | None] = Field(
        description="Share of the observed readings of a level that were forecast with it"
    )
    precision: dict[LevelKey, float | None] = Field(
        description="Share of the forecasts of a level that were right"
    )
    average_recall: Share = Field(description="All levels count the same")
    accuracy: Share = Field(description="High for every method, as most traffic is free")
    congestion_recall: float | None = Field(description="Congested and severe together")
    congestion_precision: float | None
    matrix: list[list[int]] = Field(
        description="Forecasts by observed level (row) and forecast level (column)"
    )


class BaselineScores(LevelScores):
    name: str
    label: str


class HorizonLevels(BaseModel):
    horizon_minutes: Minutes
    windows: int
    model: LevelScores
    baseline: BaselineScores = Field(description="Best simple method on validation data")
    average_recall_difference: tuple[float, float] = Field(
        description="95% confidence interval of model minus baseline"
    )


class LevelAccuracy(Response):
    """How well the stored forecasts of the test period predict the congestion levels."""

    model_version: str
    data_version: str
    levels: list[CongestionLevel] = Field(description="Slowest first")
    horizons: list[HorizonLevels]


Spread = Annotated[
    float | None,
    Field(description="Standard deviation over the training runs. Null for one run"),
]


class ErrorFigures(BaseModel):
    windows: int
    mae_kmh: float = Field(description="Mean absolute error")
    mae_spread_kmh: Spread
    rmse_kmh: float = Field(description="Root mean squared error")
    rmse_spread_kmh: Spread
    coverage: float | None = Field(
        description="Share of speeds inside the prediction interval. Null without one"
    )


class ComparedHorizon(BaseModel):
    horizon_minutes: Minutes
    all: ErrorFigures
    congested: ErrorFigures
    recall: dict[LevelKey, float | None] = Field(
        description="Share of the observed readings of a level that were forecast with it"
    )
    average_recall: Share = Field(description="All levels count the same")


class ModelSize(BaseModel):
    parameters: int | None = Field(description="Null for models made of trees")
    megabytes: float
    training_minutes: float = Field(description="Average of the training runs")
    forecast_milliseconds: float = Field(
        description="One forecast of all sensors and horizons on a laptop processor"
    )


class ComparedModel(BaseModel):
    name: str
    label: str
    family: Literal["baseline", "machine_learning", "neural_network"]
    in_use: bool = Field(description="Whether the stored forecasts come from this model")
    training_runs: int = Field(description="Figures are averages over these runs")
    validation_mae_kmh: float = Field(description="Average of the horizons")
    validation_mae_spread_kmh: Spread
    horizons: list[ComparedHorizon]
    size: ModelSize | None


class ErrorDifference(BaseModel):
    """How much lower the error is than that of the reference."""

    improvement_percent: float = Field(description="Negative if the error is higher")
    interval: tuple[float, float] = Field(
        description="95% confidence interval, from resampling whole days"
    )
    verdict: Literal["better", "worse", "not_clear"]


class HorizonDifference(ErrorDifference):
    horizon_minutes: Minutes


class NetworkDifference(BaseModel):
    name: str
    validation: ErrorDifference = Field(description="Average of the horizons")
    test: ErrorDifference = Field(description="Average of the horizons")
    horizons: list[HorizonDifference] = Field(description="On the test period")


class ModelComparison(Response):
    """All models on the same targets of the test period."""

    data_version: str
    comparison_version: str
    in_use: str = Field(description="Label of the model that made the stored forecasts")
    reference: str = Field(description="Label of the model the networks are compared with")
    chosen: str = Field(
        description="Label of the model chosen on the validation period. A network is "
        "chosen only if it is clearly better than the reference"
    )
    validation_windows: int
    test_windows: int
    models: list[ComparedModel]
    differences: list[NetworkDifference]
