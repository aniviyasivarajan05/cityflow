"""Time lost at junctions, signals and gates.

These are allowances and not measurements. Turns, U-turns and gates follow the car
profile of OSRM, an open routing engine. The time at signals is an assumption.
docs/routing.md gives the source and the reasons.
"""

import math
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.routing.graph import RoadGraph

TURN_SECONDS = 7.5
CROSSING_SECONDS = 2.0
U_TURN_SECONDS = 20.0
GATE_SECONDS = 60.0
SIGNAL_SECONDS = 15.0


def get_angle(graph: "RoadGraph", arc: int, following: int) -> float:
    """Change of direction from -180 to 180 degrees. Right turns are positive."""
    return (graph.leaving[following] - graph.arriving[arc] + 180) % 360 - 180


def rise(value: float) -> float:
    return 1 / (1 + math.exp(-value))


def get_turn_seconds(
    graph: "RoadGraph", arc: int, following: int, ends: int, drive_on_left: bool
) -> float:
    """Seconds lost between two arcs. `ends` counts the road ends at their node."""
    node = graph.nodes[graph.get_end(arc)]
    seconds = 0.0
    # Several signals of one junction follow each other directly and count once.
    if node.signal and not graph.nodes[graph.get_start(arc)].signal:
        seconds += SIGNAL_SECONDS
    if node.gate == "unclear":
        seconds += GATE_SECONDS
    if following == arc ^ 1:
        return seconds + TURN_SECONDS + U_TURN_SECONDS
    if ends > 2:
        angle = get_angle(graph, arc, following)
        size = 13 * abs(angle) / 180
        seconds += TURN_SECONDS * rise(size - 6.5)
        crosses = angle > 0 if drive_on_left else angle < 0
        circular = (
            graph.get_segment(arc).roundabout or graph.get_segment(following).roundabout
        )
        if crosses and not circular:
            seconds += CROSSING_SECONDS * rise(size - 3.25)
    return seconds
