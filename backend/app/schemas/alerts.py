from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from app.core.levels import LevelKey
from app.schemas.network import LineString

Source = Literal["historical_replay", "simulated"]
Kind = Literal["sudden_drop", "unusual_congestion", "missing_data", "stuck_sensor"]
Severity = Literal["low", "medium", "high"]
Status = Literal["new", "confirmed", "dismissed", "closed"]
Share = Annotated[float, Field(description="Share from 0 to 1")]
LocalTime = Annotated[str, Field(description="Local time as HH:MM on a simulated day")]


class Limits(BaseModel):
    """Limits of the detection. Which ones exist depends on the source."""

    deviation: float = Field(
        description="Needed distance from the normal speed, in units of its usual spread"
    )
    fall: float | None = Field(
        default=None, description="Lost share of the speed that counts as a sudden drop"
    )
    usual_congestion: float | None = Field(
        default=None,
        description="Congestion is unusual if at most this share of the readings had it",
    )
    readings: int | None = Field(
        default=None, description="Unusual readings in a row before an alert"
    )
    loss: float | None = Field(default=None, description="Needed loss of the normal speed")


class MethodResult(BaseModel):
    share_found: Share
    alerts_per_sensor_day: float


class HistoricalEvaluation(BaseModel):
    """Results with artificial events, which differ from real incidents."""

    artificial_events: int
    share_found: Share
    median_delay_minutes: float
    alerts_per_sensor_day: float
    by_size: dict[Literal["small", "medium", "large"], Share]
    methods: dict[Literal["rules", "forest", "combined"], MethodResult]


class SimulatedEvaluation(BaseModel):
    """Incidents with a known place and time, on simulated days."""

    incidents: int
    found: int
    missed: int
    false_alerts: int = Field(description="Alerts that belong to no incident")
    normal_days: int = Field(description="Simulated days without incidents")


class Counts(BaseModel):
    kind: dict[Kind, int]
    severity: dict[Severity, int]
    status: dict[Status, int]


class DataSource(BaseModel):
    """Where the readings come from, for the attribution."""

    name: str
    licence: str
    licence_url: str
    source_url: str


class SourceInfo(BaseModel):
    source: Source
    label: str
    version: str = Field(description="Changes with the data and settings of the detection")
    loaded_at: datetime
    method: Literal["rules", "forest", "combined"]
    limits: Limits
    total: int
    counts: Counts
    time_zone: str | None = Field(description="Null for simulated days, which have no date")
    first_date: date | None = Field(description="Local date")
    last_date: date | None = Field(description="Local date")
    simulated_days: list[int] | None = Field(description="Numbers of the simulated days")
    data: DataSource | None = Field(description="Null for simulated days")
    historical: HistoricalEvaluation | None
    simulated: SimulatedEvaluation | None


class AlertsInfo(BaseModel):
    """Alerts show unusual traffic. The cause is unknown."""

    sources: list[SourceInfo]


class AlertPoint(BaseModel):
    id: UUID
    kind: Kind
    severity: Severity
    status: Status
    place: str
    latitude: float
    longitude: float


class Figures(BaseModel):
    places: int = Field(description="Sensors or roads in the alert")
    duration_minutes: int
    free_flow_kmh: float | None = None
    lowest_speed_kmh: float | None = Field(
        default=None, description="Lowest speed at the first place"
    )
    normal_speed_kmh: float | None = Field(
        default=None, description="Normal speed at the time of the lowest one"
    )


class AlertSummary(AlertPoint):
    source: Source
    level: LevelKey | None = Field(description="Worst congestion level. Null for sensor faults")
    started_at: datetime | None = Field(description="Historical replay only")
    detected_at: datetime | None = Field(description="Historical replay only")
    ended_at: datetime | None = Field(description="Historical replay only")
    simulated_day: int | None = Field(description="Simulated traffic only")
    start_time: LocalTime | None
    detected_time: LocalTime | None
    end_time: LocalTime | None
    detection_minutes: int = Field(description="From the start to the detection")
    reason: str
    figures: Figures
    outdated: bool = Field(
        description="No longer found by the detection, and kept because of its history"
    )


class AlertList(BaseModel):
    source: Source
    time_zone: str | None
    total: int = Field(description="Alerts that match the filters")
    limit: int
    offset: int
    alerts: list[AlertSummary]


class AlertPoints(BaseModel):
    source: Source
    points: list[AlertPoint]


class AlertPlace(BaseModel):
    """A sensor or a road segment with its own times."""

    id: str
    name: str
    started_at: datetime | None = None
    ended_at: datetime | None = None
    start_time: LocalTime | None = None
    end_time: LocalTime | None = None
    latitude: float | None = None
    longitude: float | None = None
    geometry: LineString | None = Field(default=None, description="Course of a road")


class SpeedPoint(BaseModel):
    at: datetime | None = Field(description="Historical replay only")
    time: LocalTime | None
    actual_kmh: float | None = Field(description="Null without a usable speed")
    normal_kmh: float | None
    normal_low_kmh: float | None = Field(description="Slower than this is rare")


class StatusChange(BaseModel):
    """There are no user accounts, so it is unknown who made a change."""

    from_status: Status
    to_status: Status
    note: str | None
    changed_at: datetime


class AlertDetails(AlertSummary):
    time_zone: str | None
    interval_minutes: int
    sites: list[AlertPlace] = Field(description="First affected place first")
    series: list[SpeedPoint] = Field(description="Speeds at the first place")
    history: list[StatusChange] = Field(description="Newest first")


def check_note(value: str) -> str:
    if "\x00" in value:
        raise ValueError("The note contains a character that cannot be stored")
    return value


class StatusRequest(BaseModel):
    status: Status
    expected_status: Status | None = Field(
        default=None,
        description="Status on which the decision is based. The change is refused if the "
        "alert has another one by now",
    )
    note: (
        Annotated[
            str,
            StringConstraints(strip_whitespace=True, min_length=1, max_length=500),
            AfterValidator(check_note),
        ]
        | None
    ) = None
