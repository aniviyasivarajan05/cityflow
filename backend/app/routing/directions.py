"""Describes a route as steps, one per road."""

from dataclasses import dataclass, field

from app.routing.delays import get_angle
from app.routing.graph import RoadGraph, SegmentData
from app.routing.search import Leg, Path

CLASS_NAMES = {
    "unclassified": "minor road",
    "residential": "residential road",
    "living_street": "living street",
    "service": "service road",
}
COMPASS = (
    "north",
    "north-east",
    "east",
    "south-east",
    "south",
    "south-west",
    "west",
    "north-west",
)
# Turns below this angle count as going straight on.
STRAIGHT_DEGREES = 30
SHARP_DEGREES = 120
# Exits are only counted on roundabouts that a driver can overlook.
OVERLOOKED_M = 200
# Straight parts below this length are not worth a step of their own.
SHORT_M = 60
# An unnamed part below this length is described by the road it leads to.
LINK_M = 100


@dataclass
class Step:
    kind: str  # depart, continue, left, right, u_turn, roundabout, exit or arrive
    instruction: str
    road: str | None
    legs: list[Leg] = field(default_factory=list)

    @property
    def length_m(self) -> float:
        return sum(leg.length_m for leg in self.legs)


def describe_road(segment: SegmentData) -> str:
    if name := get_name(segment):
        return name
    if segment.roundabout:
        return "the roundabout"
    if segment.road_class.endswith("_link"):
        return "a link road"
    return f"an unnamed {CLASS_NAMES.get(segment.road_class, 'road')}"


def get_name(segment: SegmentData) -> str | None:
    """The name, or the number. A code without digits, such as MDR, is only a category."""
    if segment.name:
        return segment.name
    return segment.ref if segment.ref and any(map(str.isdigit, segment.ref)) else None


def get_turn_kind(angle: float) -> str:
    if abs(angle) < STRAIGHT_DEGREES:
        return "continue"
    return "right" if angle > 0 else "left"


def describe_turn(angle: float, road: str) -> str:
    if abs(angle) < STRAIGHT_DEGREES:
        return f"Continue onto {road}"
    side = "right" if angle > 0 else "left"
    sharp = "sharp " if abs(angle) > SHARP_DEGREES else ""
    return f"Turn {sharp}{side} onto {road}"


def continues(graph: RoadGraph, before: Leg, leg: Leg) -> bool:
    """Whether two legs belong to the same step."""
    old, new = graph.get_segment(before.arc), graph.get_segment(leg.arc)
    if old.id == new.id and before.arc != leg.arc ^ 1:
        return True
    if old.roundabout or new.roundabout:
        return old.roundabout and new.roundabout
    if before.arc == leg.arc ^ 1:
        return False
    if get_name(old) == get_name(new) and get_name(old):
        return True
    # Short unnamed parts and roads that lose their name go on as the same road.
    angle = get_angle(graph, before.arc, leg.arc)
    unnamed = not get_name(new) or not get_name(old)
    options = len(graph.turns[before.arc])
    return unnamed and (options == 1 or abs(angle) < STRAIGHT_DEGREES) and not (
        get_name(new)
    )


def count_exits(graph: RoadGraph, legs: list[Leg]) -> int:
    """Ways out that a driver passes on a roundabout, including the one taken."""
    return sum(
        any(
            not graph.get_segment(following).roundabout
            for following, _ in graph.turns[leg.arc]
        )
        for leg in legs
    )


def describe_exit(graph: RoadGraph, roundabout: Step, road: str) -> str:
    if roundabout.length_m > OVERLOOKED_M:
        return f"Leave {roundabout.road or 'the roundabout'} onto {road}"
    return f"Take exit {count_exits(graph, roundabout.legs)} onto {road}"


def shorten(steps: list[Step]) -> list[Step]:
    """Join short straight parts with the step before them."""
    result: list[Step] = []
    for step in steps:
        before = result[-1] if result else None
        if before is None or step.kind != "continue" or before.kind == "roundabout":
            result.append(step)
        elif not before.road and step.road and before.length_m < LINK_M:
            # "Turn left onto an unnamed road" becomes "Turn left onto High Road".
            joint = " on " if before.kind in ("depart", "u_turn") else " onto "
            start, _, _ = before.instruction.rpartition(joint)
            before.instruction = f"{start}{joint}{step.road}"
            before.road = step.road
            before.legs += step.legs
        elif step.length_m < SHORT_M or (before.road and before.road == step.road):
            before.legs += step.legs
        else:
            result.append(step)
    return result


def describe_route(graph: RoadGraph, path: Path) -> list[Step]:
    steps: list[Step] = []
    for index, leg in enumerate(path.legs):
        segment = graph.get_segment(leg.arc)
        road = describe_road(segment)
        if index == 0:
            heading = COMPASS[round(graph.leaving[leg.arc] / 45) % 8]
            steps.append(
                Step("depart", f"Head {heading} on {road}", get_name(segment), [leg])
            )
            continue
        before = path.legs[index - 1]
        if continues(graph, before, leg):
            steps[-1].legs.append(leg)
            steps[-1].road = steps[-1].road or get_name(segment)
            continue
        previous = graph.get_segment(before.arc)
        if leg.arc == before.arc ^ 1:
            step = Step("u_turn", f"Turn round on {road}", get_name(segment))
        elif segment.roundabout:
            step = Step("roundabout", f"Enter {road}", get_name(segment))
        elif previous.roundabout:
            step = Step("exit", describe_exit(graph, steps[-1], road), get_name(segment))
        else:
            angle = get_angle(graph, before.arc, leg.arc)
            step = Step(
                get_turn_kind(angle), describe_turn(angle, road), get_name(segment)
            )
        step.legs.append(leg)
        steps.append(step)
    steps = shorten(steps)
    steps.append(Step("arrive", "Arrive at the destination", steps[-1].road))
    return steps
