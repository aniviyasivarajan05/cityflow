from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

SignalKind = Literal["mapped", "guessed", "hypothetical"]
PlanKind = Literal["default", "fixed", "actuated", "max_pressure"]
Scope = Literal["mapped", "hypothetical"]
Verdict = Literal["better", "worse", "not_clear"]


class SeedSpread(BaseModel):
    """Average over the seeds and the standard deviation between them."""

    mean: float | None
    sd: float | None


class Difference(BaseModel):
    """A value with the reference and with a plan, on the same trips."""

    before: SeedSpread
    after: SeedSpread
    change: SeedSpread
    clear: bool = Field(description="False if the change is within the spread of chance")
    seeds: int


class ListedSignal(BaseModel):
    """A signal of the study area as the simulation knows it."""

    signal: str
    kind: Literal["mapped", "guessed"] = Field(
        description="Mapped in OpenStreetMap, or guessed by the network tool"
    )
    mapped_points: int
    longitude: float
    latitude: float
    roads: list[str]


class Inventory(BaseModel):
    signals: list[ListedSignal]
    crossings: int = Field(
        description="Places where people hold up traffic. They are no signals on the road"
    )
    mapped_crossings: int


class Rule(BaseModel):
    key: str
    label: str
    value: Any
    unit: str
    source: str


class SignalCase(BaseModel):
    key: str
    label: str
    description: str
    start: str
    end: str


class JunctionApproach(BaseModel):
    approach: str
    name: str
    side: str = Field(description="Side from which the road reaches the junction")
    lanes: int
    crossing_m: float
    phases: list[int] = Field(description="Phases with green, counted from 0")
    segment_id: int | None
    peak_vehicles: int = Field(description="Simulated vehicles an hour in the evening peak")


class SignalJunction(BaseModel):
    key: str
    name: str
    kind: SignalKind
    reason: str
    longitude: float
    latitude: float
    phases: int
    approaches: list[JunctionApproach]


class TestedValue(BaseModel):
    name: str
    value: float
    travel_s: list[float]


class SignalOverview(BaseModel):
    """What was compared and how. Nothing in it is a measurement."""

    kind: Literal["simulated"] = "simulated"
    version: str
    program: str
    outdated: bool = Field(description="The roads or the simulated weekday have changed since")
    generated_at: datetime
    inventory: Inventory
    junctions: list[SignalJunction]
    cases: list[SignalCase]
    rules: list[Rule]
    design: list[Rule]
    tuning_seeds: list[int]
    comparison_seeds: list[int]
    need_detectors: list[PlanKind]
    chosen: dict[str, float]
    tested: list[TestedValue]
    simulation_minutes: float


class PhaseGreen(BaseModel):
    """Greens of a phase in the simulated hour, over all seeds."""

    mean: float | None
    shortest: int | None
    longest: int | None
    count: float


class PlanTiming(BaseModel):
    junction: str
    plan: PlanKind
    shortest: list[int]
    longest: list[int]
    green: list[int] = Field(description="Empty for plans without fixed times")
    cycle: int | None
    calculated_cycle: float | None = Field(description="Webster's cycle before rounding")
    flow_ratios: list[float]
    gap: float | None
    decision: int | None
    greens: list[PhaseGreen]
    example: list[tuple[int, int, int]] = Field(
        description="Phase, start and length in seconds within the first minutes of one seed"
    )


class AreaFigures(BaseModel):
    travel_with_unfinished_s: Difference = Field(description="All trips")
    travel_s: Difference = Field(description="Trips that finished in both runs")
    delay_s: Difference
    distance_m: Difference
    queue_m: Difference
    not_completed: Difference
    trips: Difference
    teleported: Difference = Field(description="Vehicles moved on after standing too long")
    gridlock_minutes: Difference


class QueuePlace(BaseModel):
    junction_id: int
    roads: list[str]
    longitude: float
    latitude: float
    change: SeedSpread
    clear: bool
    seeds: int


class RoadChange(BaseModel):
    id: int
    name: str | None


class SeedTravel(BaseModel):
    seed: int
    travel_before_s: float
    travel_after_s: float


class ApproachResult(BaseModel):
    junction: str
    approach: str
    wait_s: Difference
    longest_wait_s: Difference
    queue: Difference
    longest_queue: Difference
    stops: Difference
    vehicles: Difference


class PlanResult(BaseModel):
    plan: PlanKind
    verdict: Verdict
    area: AreaFigures
    against: dict[PlanKind, Difference] = Field(
        description="Average travel time compared with the other plans"
    )
    seeds: list[SeedTravel]
    longer_queues: list[QueuePlace]
    gained: list[RoadChange] = Field(description="Roads with clearly more vehicles")
    lost: list[RoadChange]
    approaches: list[ApproachResult]


class SignalComparison(BaseModel):
    """Plans at the junctions of one group, compared with the reference on the same trips."""

    kind: Literal["simulated"] = "simulated"
    version: str
    outdated: bool
    case: str
    scope: Scope
    timings: list[PlanTiming]
    plans: list[PlanResult]
