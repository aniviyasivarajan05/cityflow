"""Draws small road maps in the format of Overpass."""

from typing import Any

from data_pipeline.network.graph import (
    Area,
    Network,
    Segment,
    build_network,
    get_degree_lengths,
)

LONGITUDE, LATITUDE = 76.0, 10.0
EAST, NORTH = get_degree_lengths(LATITUDE)
AREA = Area(LONGITUDE, LATITUDE, 5000)


class RoadMap:
    """Points are placed in metres east and north of the centre."""

    def __init__(self) -> None:
        self.elements: list[dict[str, Any]] = []

    def point(self, number: int, east: float, north: float, **tags: str) -> None:
        self.elements.append(
            {
                "type": "node",
                "id": number,
                "lon": LONGITUDE + east / EAST,
                "lat": LATITUDE + north / NORTH,
                "tags": tags,
            }
        )

    def road(
        self, number: int, points: list[int], highway: str = "residential", **tags: str
    ) -> None:
        self.elements.append(
            {
                "type": "way",
                "id": number,
                "nodes": points,
                "tags": {"highway": highway, **tags},
            }
        )

    def restrict(
        self, number: int, kind: str, start: int, via: int, end: int, **tags: str
    ) -> None:
        self.elements.append(
            {
                "type": "relation",
                "id": number,
                "members": [
                    {"type": "way", "ref": start, "role": "from"},
                    {"type": "node", "ref": via, "role": "via"},
                    {"type": "way", "ref": end, "role": "to"},
                ],
                "tags": {"type": "restriction", "restriction": kind, **tags},
            }
        )

    def build(self, area: Area = AREA) -> Network:
        return build_network(self.elements, area)


def find_segments(network: Network, way: int) -> list[Segment]:
    return [segment for segment in network.segments if segment.osm_way_id == way]


def get_points(network: Network, way: int) -> list[tuple[int, int]]:
    """Start and end of each segment as numbers of OpenStreetMap points."""
    return [(s.start // 10, s.end // 10) for s in find_segments(network, way)]


def get_kinds(network: Network) -> dict[int, str]:
    return {j.osm_node_id: j.kind for j in network.junctions.values()}


def create_cross() -> RoadMap:
    """Two roads that share the point 1, with ends 100 m away."""
    roads = RoadMap()
    roads.point(1, 0, 0)
    for number, east, north in ((2, -100, 0), (3, 100, 0), (4, 0, -100), (5, 0, 100)):
        roads.point(number, east, north)
    return roads
