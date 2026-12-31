from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field, StringConstraints

from app.schemas.network import LineString
from app.schemas.simulation import Spread

ScenarioState = Literal["queued", "running", "finished", "failed", "cancelled"]
Direction = Literal["both", "forward", "backward"]
Time = Annotated[
    str,
    Field(
        pattern=r"^([01]\d|2[0-3]):[0-5]\d$",
        description="Local time as HH:MM in steps of 15 minutes",
        examples=["17:00"],
    ),
]
LARGEST_ID = 2**63 - 1


class Closure(BaseModel):
    segment_id: int = Field(ge=1, le=LARGEST_ID)
    direction: Direction = Field(
        default="both",
        description="Closed direction. Forward runs from the start to the end of the shape",
    )


class ScenarioRequest(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    # The exact limits belong to the simulation. This one only bounds the size of a request.
    closures: list[Closure] = Field(min_length=1, max_length=200)
    closure_start: Time
    closure_end: Time
    window_start: Time
    window_end: Time
    level: str = Field(max_length=40, description="Key of a demand level")


class DemandLevel(BaseModel):
    """An assumption about the traffic, which was not measured."""

    key: str
    label: str
    description: str
    centre_trips: int = Field(
        description="Additional trips a day that pass Swaraj Round on their way"
    )
    seconds_per_minute: float | None = Field(
        description="Average computing time for each simulated minute of earlier scenarios"
    )


class Limits(BaseModel):
    most_closed_roads: int
    shortest_closure_minutes: int
    longest_closure_minutes: int
    shortest_window_minutes: int
    longest_window_minutes: int
    earliest_time: str
    latest_time: str
    largest_isolated_share: float
    most_waiting: int
    time_limit_minutes: int


class TwinInfo(BaseModel):
    kind: Literal["simulated"] = "simulated"
    program: str | None = Field(
        description="Name and release of the simulation program. Null if the stored settings "
        "are older than this field"
    )
    version: str = Field(
        description="Identifies the roads, the settings and the program behind the results. "
        "Not the release of the program"
    )
    network_data_date: datetime
    limits: Limits
    levels: list[DemandLevel]
    seeds: int = Field(description="Repetitions with other random numbers")
    warm_up_minutes: int
    clearing_minutes: int = Field(
        description="Time after the window in which its trips can still finish"
    )
    informed_share: float = Field(
        description="Share of the drivers who know of a closure before they reach it"
    )


class TwinRoad(BaseModel):
    id: int
    name: str | None
    road_class: str
    length_m: float
    directions: list[Literal["forward", "backward"]] = Field(
        description="Directions with traffic, compared with the shape"
    )
    geometry: LineString


class TwinRoads(BaseModel):
    version: str
    roads: list[TwinRoad]


class WorkerStatus(BaseModel):
    state: Literal["running", "stopped", "unknown"] = Field(
        description="Unknown means that the queue cannot be reached"
    )


class ScenarioSummary(BaseModel):
    id: UUID
    name: str
    example: bool
    level: str
    closures: list[Closure]
    closure_start: str
    closure_end: str
    window_start: str
    window_end: str
    state: ScenarioState
    cancel_requested: bool
    progress: float
    step: str | None
    error: str | None
    outdated: bool = Field(description="The roads or the assumptions have changed since")
    created_at: datetime
    finished_at: datetime | None
    seconds: float | None = Field(description="Computing time of the finished scenario")
    baseline_reused: bool | None


class ScenarioList(BaseModel):
    version: str = Field(description="Scenarios with another version are outdated")
    worker: WorkerStatus
    scenarios: list[ScenarioSummary]


class CreatedScenario(BaseModel):
    scenario: ScenarioSummary
    reused: bool = Field(description="An identical scenario existed and was not added again")
    warning: str | None = Field(description="Roads that cannot be used during the closure")


class Difference(BaseModel):
    """Averages over the seeds without and with the closure, with standard deviations."""

    before: Spread
    after: Spread
    change: Spread = Field(description="Differences between the two runs of each seed")
    clear: bool = Field(
        description="The difference is larger than expected from random variation"
    )
    seeds: int


class Outcomes(BaseModel):
    finished: Difference
    unfinished: Difference = Field(description="Still driving at the end of the run")
    never_entered: Difference = Field(description="Waited until the end for a gap to start")
    cannot_start: Difference = Field(description="Started on a closed or isolated road")
    cannot_reach: Difference = Field(description="The destination was closed or isolated")


class Problems(BaseModel):
    """Of the whole run, with the time before and after the window."""

    teleported: Difference = Field(description="Vehicles moved on after standing too long")
    overlaps: Difference
    gridlock_minutes: Difference


class Figures(BaseModel):
    travel_s: Difference = Field(description="Average of trips that finished in both runs")
    delay_s: Difference = Field(description="Average of trips that finished in both runs")
    distance_m: Difference = Field(description="Average of trips that finished in both runs")
    travel_with_unfinished_s: Difference = Field(
        description="Average with trips that did not finish, up to the end of the run"
    )
    queue_m: Difference = Field(description="Length of all queues at the same time")
    standing: Difference = Field(description="Vehicles that stand at the same time")
    not_completed: Difference
    trips: Difference
    compared_trips: Difference
    outcomes: Outcomes
    problems: Problems


class JunctionQueue(BaseModel):
    junction_id: int
    roads: list[str]
    longitude: float
    latitude: float
    before: Spread
    after: Spread
    change: Spread
    clear: bool
    seeds: int


class SeedComparison(BaseModel):
    seed: int
    trips: int
    not_completed_before: int
    not_completed_after: int


class IsolatedRoads(BaseModel):
    segments: list[int]
    length_m: float
    share: float


class SegmentChange(BaseModel):
    """Traffic on both directions of a road within the window."""

    id: int
    vehicles_before: float
    vehicles_after: float
    vehicles_change_sd: float | None
    vehicles_clear: bool
    speed_kmh_before: float | None
    speed_kmh_after: float | None
    standing_before: float
    standing_after: float


class ScenarioResults(BaseModel):
    figures: Figures
    gained: list[int] = Field(description="Roads with the largest clear increase")
    lost: list[int] = Field(description="Open roads with the largest clear decrease")
    junctions: list[JunctionQueue]
    seeds: list[SeedComparison]
    isolated: IsolatedRoads
    ring_vehicles_per_hour: int | None = Field(
        description="Busiest part of Swaraj Round without the closure"
    )
    segments: list[SegmentChange]


class ScenarioDetails(BaseModel):
    kind: Literal["simulated"] = "simulated"
    worker: WorkerStatus
    scenario: ScenarioSummary
    results: ScenarioResults | None
