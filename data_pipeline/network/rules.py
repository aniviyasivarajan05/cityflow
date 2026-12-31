"""Finds what limits driving beyond the shape of the roads: gates, signals and turns.

The graph itself stays as it is. Routing applies these rules when it reads the network.
"""

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from typing import Any

from data_pipeline.network.attributes import ACCESS_KEYS, CLOSED, OPEN, Tags
from data_pipeline.network.graph import LEVELS_PER_POINT, Network
from data_pipeline.validation import Finding

GATES = {"gate", "lift_gate", "swing_gate", "bollard", "block", "chain"}
# Turn restrictions name their exceptions. These values include cars.
CARS = {"motorcar", "motor_vehicle", "vehicle"}


@dataclass(frozen=True)
class RoadPoint:
    """A gate or signal on a stored road, at a junction or between two."""

    # The number of the junction, or of the point if it is within a segment
    id: int
    osm_node_id: int
    kind: str  # gate or traffic_signals
    # open, closed or unclear for gates
    access: str | None
    junction_id: int | None
    segment_id: int | None
    tags: Tags
    longitude: float
    latitude: float


@dataclass(frozen=True)
class TurnRestriction:
    id: int
    kind: str
    junction_id: int | None
    from_way_id: int | None
    to_way_id: int | None
    # Why the restriction cannot be used, or None if it is applied
    problem: str | None


@dataclass(frozen=True)
class DrivingRules:
    points: list[RoadPoint]
    restrictions: list[TurnRestriction]
    # Gates on roads that are not stored, mostly private ones
    gates_elsewhere: int

    def summarise(self) -> dict[str, Any]:
        gates = [point for point in self.points if point.kind == "gate"]
        access = Counter(gate.access for gate in gates)
        return {
            "gates": {name: access[name] for name in ("open", "closed", "unclear")},
            "gates_elsewhere": self.gates_elsewhere,
            "unclear_gates": [
                gate.osm_node_id for gate in gates if gate.access == "unclear"
            ],
            "traffic_signals": len(self.points) - len(gates),
            "turn_restrictions": {
                "applied": sum(r.problem is None for r in self.restrictions),
                "not_applied": [asdict(r) for r in self.restrictions if r.problem],
            },
        }


def read_gate_access(tags: Tags) -> str:
    """Whether cars may pass, by the most specific access tag."""
    for key in ACCESS_KEYS:
        value = tags.get(key)
        if value in CLOSED:
            return "closed"
        if value in OPEN:
            return "open"
    return "closed" if tags.get("locked") == "yes" else "unclear"


def read_point_kind(tags: Tags) -> tuple[str, str | None] | None:
    if tags.get("barrier") in GATES:
        return "gate", read_gate_access(tags)
    if tags.get("highway") == "traffic_signals":
        return "traffic_signals", None
    return None


def find_points(
    network: Network, elements: list[dict[str, Any]]
) -> tuple[list[RoadPoint], int]:
    junctions: dict[int, list[int]] = defaultdict(list)
    for junction in network.junctions.values():
        junctions[junction.osm_node_id].append(junction.id)
    # A point between two junctions belongs to one segment only.
    within = {
        point: segment.id
        for segment in network.segments
        for point in segment.points[1:-1]
    }
    points = []
    gates_elsewhere = 0
    for item in elements:
        if item["type"] != "node" or not (kind := read_point_kind(item.get("tags", {}))):
            continue
        location = (item["lon"], item["lat"])
        places = [(number, number, None) for number in sorted(junctions[item["id"]])]
        if not places and location in within:
            number = item["id"] * LEVELS_PER_POINT
            places = [(number, None, within[location])]
        if not places:
            gates_elsewhere += kind[0] == "gate"
        points += [
            RoadPoint(
                number, item["id"], *kind, junction, segment, item["tags"], *location
            )
            for number, junction, segment in places
        ]
    return sorted(points, key=lambda point: point.id), gates_elsewhere


def read_restriction(network: Network, item: dict[str, Any]) -> TurnRestriction:
    tags = item["tags"]
    kind = tags.get("restriction:motorcar") or tags.get("restriction", "")
    members: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for member in item["members"]:
        members[member["role"]].append(member)

    def build(problem: str | None, *ids: int | None) -> TurnRestriction:
        junction, start, end = ids or (None, None, None)
        return TurnRestriction(item["id"], kind, junction, start, end, problem)

    if CARS & set(tags.get("except", "").split(";")):
        return build("does not apply to cars")
    if not kind.startswith(("no_", "only_")):
        return build("limited to certain times or vehicles")
    if [m["type"] for m in members["via"]] != ["node"]:
        return build("spans more than one junction")
    if len(members["from"]) != 1 or len(members["to"]) != 1:
        return build("names several roads")
    via, start, end = (members[role][0]["ref"] for role in ("via", "from", "to"))
    meeting: dict[int, list[int]] = defaultdict(list)
    for segment in network.segments:
        for number in (segment.start, segment.end):
            if number // LEVELS_PER_POINT == via:
                meeting[number].append(segment.osm_way_id)
    for number, ways in sorted(meeting.items()):
        if start in ways and end in ways:
            if ways.count(start) > 1 or ways.count(end) > 1:
                return build("one of its roads passes through the junction")
            return build(None, number, start, end)
    return build("its roads do not meet in the network")


def find_rules(network: Network, elements: list[dict[str, Any]]) -> DrivingRules:
    points, gates_elsewhere = find_points(network, elements)
    restrictions = [
        read_restriction(network, item)
        for item in elements
        if item["type"] == "relation" and item["tags"].get("type") == "restriction"
    ]
    return DrivingRules(
        points, sorted(restrictions, key=lambda r: r.id), gates_elsewhere
    )


def check_rules(rules: DrivingRules) -> Finding:
    summary = rules.summarise()
    gates, turns = summary["gates"], summary["turn_restrictions"]
    unusable = len(turns["not_applied"])
    return Finding(
        "driving_rules",
        "warning" if gates["unclear"] or unusable else "info",
        f"{gates['closed']} gates are closed, {gates['open']} are open and "
        f"{gates['unclear']} have no clear access. {summary['gates_elsewhere']} more are "
        f"on roads that are not stored. {turns['applied']} turn restrictions apply and "
        f"{unusable} cannot be used",
        summary,
    )
