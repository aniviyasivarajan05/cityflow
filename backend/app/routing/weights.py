"""Turns speeds into the cost of every arc.

Searches read their costs from here only. To route with other speeds, such as live ones,
pass a list with one speed per arc to `build_weights`. The estimate of A* follows from
the same speeds, so it stays valid.
"""

from dataclasses import dataclass
from typing import Literal

from app.routing.emissions import IDLE_GRAMS_PER_SECOND, get_grams_per_metre
from app.routing.graph import RoadGraph

type Objective = Literal["fastest", "shortest", "lowest_emissions"]


@dataclass(frozen=True)
class Weights:
    """Costs in seconds, metres or grams, depending on the objective."""

    arcs: list[float]
    # Cost of one second lost at a junction
    per_second: float
    # Lowest possible cost per metre of straight line, for the estimate of A*
    per_metre: float


def get_stored_speeds(graph: RoadGraph) -> list[float]:
    """Mapped or assumed speeds in km/h. Both directions of a road are equal."""
    return [
        graph.segments[piece.segment].speed_kmh
        for piece in graph.pieces
        for _ in range(2)
    ]


def build_weights(
    graph: RoadGraph, speeds_kmh: list[float], objective: Objective
) -> Weights:
    if objective == "shortest":
        rates = dict.fromkeys(set(speeds_kmh), 1.0)
        per_second = 0.0
    elif objective == "fastest":
        rates = {speed: 3.6 / speed for speed in set(speeds_kmh)}
        per_second = 1.0
    else:
        rates = {speed: get_grams_per_metre(speed) for speed in set(speeds_kmh)}
        per_second = IDLE_GRAMS_PER_SECOND
    return Weights(
        arcs=[
            graph.pieces[arc >> 1].length_m * rates[speed]
            for arc, speed in enumerate(speeds_kmh)
        ],
        per_second=per_second,
        per_metre=min(rates.values()) * graph.straightness,
    )
