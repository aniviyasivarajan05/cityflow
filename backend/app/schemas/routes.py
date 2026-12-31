from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.routing.weights import Objective
from app.schemas.network import Coordinates, LineString

NOTE = "Estimated from mapped and assumed speeds, without live traffic."


class RoutePoint(Coordinates):
    """The chosen place and the nearest point on a road, where the route starts or ends."""

    road_latitude: float
    road_longitude: float
    distance_m: float = Field(description="Straight line from the place to the road")
    segment_id: int
    road: str | None


class RouteStep(BaseModel):
    kind: Literal[
        "depart",
        "continue",
        "left",
        "right",
        "u_turn",
        "roundabout",
        "exit",
        "arrive",
    ]
    instruction: str
    road: str | None
    distance_m: float
    duration_s: float
    position: Coordinates
    segment_id: int | None = Field(
        description="Longest road segment of the step, for closing the road"
    )


class Route(BaseModel):
    distance_m: float
    duration_s: float = Field(description="Without live traffic")
    junction_delay_s: float = Field(description="Part of the duration")
    co2_g: float = Field(
        description="CO2 equivalent from the exhaust. An estimate for comparison only"
    )
    assumed_speed_share: float = Field(
        description="Share of the distance without a mapped speed limit"
    )
    overlap: float = Field(
        description="Length shared with the first route, as a share of the shorter one"
    )
    road_names: list[str] = Field(description="Longest first")
    unclear_gates: list[Coordinates] = Field(
        description="Gates on the way whose access is not mapped"
    )
    segment_ids: list[int]
    steps: list[RouteStep]
    geometry: LineString


class RoutePlan(BaseModel):
    note: str = NOTE
    objective: Objective
    algorithm: Literal["a_star", "dijkstra"]
    explored: int = Field(description="Road directions examined for the first route")
    start: RoutePoint
    destination: RoutePoint
    closed_segments: list[int]
    routes: list[Route] = Field(description="Best route first, then alternatives")
    original: Route | None = Field(
        description="The best route without the closures. Null if nothing is closed"
    )


class GraphSize(BaseModel):
    nodes: int
    arcs: int = Field(description="Roads by direction of travel")
    turns: int
    megabytes: float = Field(description="Approximate")


class GateCounts(BaseModel):
    open: int
    closed: int
    unclear: int


class Vehicle(BaseModel):
    name: str
    source: str
    source_url: str
    source_licence: str


class Allowances(BaseModel):
    """Seconds added to the driving time. Assumptions, not measurements."""

    turn: float = Field(description="Most for a sharp turn")
    crossing: float = Field(description="Added when crossing oncoming traffic")
    u_turn: float
    signal: float
    unclear_gate: float


class RoutingInfo(BaseModel):
    city: str
    centre: Coordinates
    radius_km: float
    data_date: datetime
    version: str
    graph: GraphSize
    gates: GateCounts
    unclear_gates: list[Coordinates]
    turn_restrictions: int
    traffic_signals: int
    snap_limit_m: float
    overlap_limit: float
    vehicle: Vehicle
    allowances: Allowances
