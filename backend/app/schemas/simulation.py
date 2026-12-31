from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.network import LineString

SegmentStatus = Literal["speed", "few_vehicles"]


class Spread(BaseModel):
    """Average over the seeds and the standard deviation between them."""

    mean: float | None
    sd: float | None


class Assumption(BaseModel):
    key: str
    label: str
    value: Any
    basis: Literal["sourced", "assumed"]
    reason: str
    source: str | None
    source_title: str | None


class SeedRun(BaseModel):
    """Vehicles and problems of one repetition, including the warm-up."""

    seed: int
    requested: int
    inserted: int
    never_entered: int = Field(description="Vehicles that did not start before the end")
    unfinished: int = Field(description="Vehicles still driving at the end")
    teleported: int = Field(description="Vehicles moved on after standing too long")
    collisions: int = Field(description="Overlapping vehicles, which drive on")
    gridlock_minutes: int = Field(
        description="Longest time in which at least half of the vehicles stood"
    )


class StudyArea(BaseModel):
    latitude: float
    longitude: float
    radius_m: float
    segments: int
    length_km: float
    matched_length_share: float
    segments_without_traffic: int


class NetworkInterval(BaseModel):
    """Values of the whole area in 15 minutes."""

    time: str = Field(description="Start of the interval, local time")
    speed_kmh: Spread
    vehicles: Spread = Field(description="Vehicles on the roads at the same time")
    queue_vehicles: Spread = Field(description="Vehicles standing at the same time")
    congested_share: Spread = Field(
        description="Share of the length with enough vehicles that is congested"
    )


class SimulationInfo(BaseModel):
    """Description of the simulated weekday. Nothing in it is a measurement."""

    kind: Literal["simulated"] = "simulated"
    program: str = Field(description="Name and release of the simulation program")
    version: str = Field(
        description="Identifies the roads, the assumptions and the program behind the results. "
        "Not the release of the program"
    )
    loaded_at: datetime
    network_data_date: datetime
    first_time: str
    last_time: str
    interval_minutes: int
    few_vehicles: float = Field(
        description="Intervals with fewer vehicles have no reliable speed"
    )
    congestion_ratio: float
    trips_per_seed: int = Field(description="Average, without the warm-up")
    area: StudyArea
    seeds: list[SeedRun]
    intervals: list[NetworkInterval]
    assumptions: list[Assumption]


class SimulatedRoad(BaseModel):
    id: int
    name: str | None
    road_class: str
    length_m: float
    free_flow_kmh: float | None = Field(
        description="Speed on almost empty roads in the simulation"
    )
    problem: str | None = Field(description="Why the segment has no results")
    geometry: LineString


class SimulatedRoads(BaseModel):
    version: str
    roads: list[SimulatedRoad]


class SegmentState(BaseModel):
    id: int
    status: SegmentStatus
    vehicles: float = Field(description="Average number in 15 minutes, both directions")
    speed_kmh: float | None = Field(description="Null with too few vehicles")
    speed_ratio: float | None = Field(description="Share of the free-flow speed")
    queue_vehicles: float


class SlowRoad(SegmentState):
    name: str | None
    road_class: str
    length_m: float


class NetworkState(BaseModel):
    kind: Literal["simulated"] = "simulated"
    version: str = Field(description="Results with another version belong to other roads")
    time: str
    until: str
    summary: NetworkInterval
    judged_segments: int = Field(description="Segments with enough vehicles")
    segments: list[SegmentState]
    slowest: list[SlowRoad] = Field(description="Lowest share of the free-flow speed")


class SegmentInterval(BaseModel):
    time: str
    status: SegmentStatus
    vehicles: Spread
    speed_kmh: Spread = Field(description="Empty with too few vehicles")
    speed_ratio: float | None
    queue_vehicles: Spread
    waiting_seconds: float | None = Field(description="Standing time per vehicle")


class SegmentDay(BaseModel):
    kind: Literal["simulated"] = "simulated"
    version: str = Field(description="Results with another version belong to other roads")
    id: int
    name: str | None
    road_class: str
    oneway: bool
    length_m: float
    free_flow_kmh: float | None
    problem: str | None
    intervals: list[SegmentInterval] = Field(description="Empty without results")
