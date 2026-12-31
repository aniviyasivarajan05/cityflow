from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

ValueSource = Literal["mapped", "assumed", "corrected"]


class Coordinates(BaseModel):
    latitude: float
    longitude: float


class NetworkSource(BaseModel):
    name: str
    url: str
    licence: str
    licence_url: str
    attribution: str


class ClassLength(BaseModel):
    road_class: str = Field(description="Value of the OpenStreetMap highway tag")
    road_group: str = Field(description="Classes that share a colour and a filter")
    segments: int
    length_km: float
    assumed_speed_kmh: float = Field(
        description="Used where no speed limit is mapped. Not a legal limit"
    )
    mapped_speed_segments: int


class ValueShare(BaseModel):
    """How many segments have the value in OpenStreetMap."""

    mapped_segments: int
    mapped_share: float
    mapped_length_share: float


class ValueShares(BaseModel):
    name: ValueShare
    oneway: ValueShare
    lanes: ValueShare
    speed: ValueShare
    bridge: ValueShare


class RoutingNetwork(BaseModel):
    """The largest part in which every place can be reached from every other."""

    junctions: int
    segments: int
    length_km: float


class ExcludedPart(BaseModel):
    segments: int
    length_km: float


class ExcludedRoads(BaseModel):
    roads: int
    length_km: float


class Exclusions(ExcludedPart):
    """Stored roads that are not part of the routing network."""

    junctions: int
    separate_parts: int
    reasons: dict[str, ExcludedPart]
    roads_left_out: dict[str, ExcludedRoads] = Field(
        description="Roads that are not stored at all, by reason"
    )


class NetworkSummary(BaseModel):
    city: str
    centre: Coordinates
    radius_km: float
    source: NetworkSource
    data_date: datetime = Field(description="State of OpenStreetMap in the extract")
    version: str = Field(description="Changes whenever a network is loaded")
    junctions: int
    dead_ends: int
    connectors: int = Field(description="Points where only an attribute changes")
    boundary_points: int
    segments: int
    length_km: float
    oneway_length_km: float
    bridges: int
    classes: list[ClassLength]
    sources: ValueShares
    routing: RoutingNetwork
    excluded: Exclusions
    importance_spacing_m: float = Field(
        description="Shortest distance between two listed important junctions"
    )


class SourcedBool(BaseModel):
    value: bool
    source: ValueSource


class SourcedNumber(BaseModel):
    value: float
    source: ValueSource


class SegmentEnd(Coordinates):
    id: int
    kind: Literal["junction", "dead_end", "connector", "boundary"]
    name: str | None
    roads: list[str]


class LineString(BaseModel):
    """GeoJSON geometry."""

    type: Literal["LineString"]
    coordinates: list[tuple[float, float]]


class SegmentDetails(BaseModel):
    id: int
    osm_way_id: int
    osm_url: str
    name: str | None
    ref: str | None
    road_class: str
    road_group: str
    oneway: SourcedBool = Field(description="One-way traffic runs from start to end")
    lanes: SourcedNumber = Field(
        description="Lanes of both directions together. Corrected if the simulation of the "
        "city centre uses another number than the source"
    )
    mapped_lanes: int | None = Field(
        description="Number in the source if it was corrected"
    )
    speed_kmh: SourcedNumber = Field(
        description="Mapped speed limit or an assumption, which is not a legal limit"
    )
    bridge: SourcedBool
    tunnel: bool
    roundabout: bool
    length_m: float = Field(description="Calculated from the shape")
    free_flow_seconds: float
    routable: bool = Field(description="Part of the routing network")
    start: SegmentEnd
    end: SegmentEnd
    geometry: LineString


class Bounds(BaseModel):
    west: float
    south: float
    east: float
    north: float


class Road(BaseModel):
    """All segments with the same name."""

    name: str
    refs: list[str]
    road_group: str = Field(description="Group with the greatest length")
    segments: int
    length_km: float
    longest_segment_id: int
    middle: Coordinates = Field(description="Middle of the longest segment")
    bounds: Bounds


class RoadSearch(BaseModel):
    query: str
    roads: list[Road]


class ImportantJunction(Coordinates):
    rank: int
    id: int
    name: str | None
    roads: list[str]
    degree: int = Field(description="Number of segment ends that meet here")
    route_share: float = Field(
        description="Share of the fastest routes between all places that pass through. "
        "Describes the structure of the network and not traffic volume"
    )


class ImportantJunctions(BaseModel):
    places: int = Field(description="Junctions and road ends between which routes run")
    junctions: list[ImportantJunction]
