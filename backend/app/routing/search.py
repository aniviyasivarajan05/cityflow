"""Dijkstra's algorithm and A* on the arcs of the road graph."""

import heapq
import math
import time
from collections.abc import Collection
from dataclasses import dataclass

from app.routing.graph import RoadGraph, Snap
from app.routing.weights import Weights

GOAL = -1
CHECK_INTERVAL = 2048


class SearchTimeoutError(Exception):
    pass


@dataclass(frozen=True)
class Leg:
    """The part of an arc that a route uses, in metres along the arc."""

    arc: int
    from_m: float
    to_m: float
    # Seconds lost before this leg
    delay_seconds: float = 0.0

    @property
    def length_m(self) -> float:
        return self.to_m - self.from_m


@dataclass(frozen=True)
class Path:
    legs: tuple[Leg, ...]
    cost: float


@dataclass(frozen=True)
class Result:
    path: Path | None
    explored: int


def close(weights: Weights, graph: RoadGraph, segments: Collection[int]) -> Weights:
    """Return weights in which nobody can use these segments. The original stays."""
    if not segments:
        return weights
    arcs = weights.arcs.copy()
    for segment in segments:
        for piece in graph.pieces_by_segment.get(segment, ()):
            arcs[2 * piece] = arcs[2 * piece + 1] = math.inf
    return Weights(arcs, weights.per_second, weights.per_metre)


def get_offset(graph: RoadGraph, snap: Snap, arc: int) -> float:
    """Distance of a snapped point from the start of an arc."""
    if arc & 1:
        return graph.pieces[snap.piece].length_m - snap.offset_m
    return snap.offset_m


def search(
    graph: RoadGraph,
    weights: Weights,
    origin: Snap,
    destination: Snap,
    *,
    estimate: bool = True,
    deadline: float = math.inf,
) -> Result:
    """Find the cheapest route. With `estimate` this is A*, otherwise Dijkstra.

    The estimate is the straight line to the destination at the lowest cost per metre of
    any road. It never exceeds the true cost, so both give a route of the same cost.
    """
    costs, turns, nodes = weights.arcs, graph.turns, graph.nodes
    per_second = weights.per_second
    per_metre = weights.per_metre if estimate else 0.0
    target_x, target_y = graph.projection.project(
        destination.longitude, destination.latitude
    )
    remaining: dict[int, float] = {}

    def get_remaining(arc: int) -> float:
        node = graph.get_end(arc)
        if node not in remaining:
            place = nodes[node]
            remaining[node] = per_metre * math.hypot(
                place.x - target_x, place.y - target_y
            )
        return remaining[node]

    def get_arcs(snap: Snap) -> list[int]:
        arcs = (2 * snap.piece, 2 * snap.piece + 1)
        return [a for a in arcs if graph.allowed[a] and costs[a] < math.inf]

    best: dict[int, float] = {}
    parents: dict[int, int] = {}
    goal_cost, goal_arc, goal_parent = math.inf, GOAL, GOAL
    queue: list[tuple[float, int]] = []
    # Cost from the start of each arc at the destination to the destination itself
    last_costs: dict[int, float] = {}
    for arc in get_arcs(destination):
        length = graph.pieces[arc >> 1].length_m
        share = get_offset(graph, destination, arc) / length
        last_costs[arc] = share * costs[arc]
    for arc in get_arcs(origin):
        length = graph.pieces[arc >> 1].length_m
        start = get_offset(graph, origin, arc)
        best[arc] = (1 - start / length) * costs[arc]
        heapq.heappush(queue, (best[arc] + get_remaining(arc), arc))
        if arc in last_costs:
            end = get_offset(graph, destination, arc)
            cost = (end - start) / length * costs[arc]
            if end >= start and cost < goal_cost:
                goal_cost, goal_arc = cost, arc
    if goal_arc != GOAL:
        heapq.heappush(queue, (goal_cost, GOAL))

    done: set[int] = set()
    while queue:
        _, arc = heapq.heappop(queue)
        if arc == GOAL:
            legs = build_legs(graph, origin, destination, parents, goal_arc, goal_parent)
            return Result(Path(legs, goal_cost), len(done))
        if arc in done:
            continue
        done.add(arc)
        if len(done) % CHECK_INTERVAL == 0 and time.monotonic() > deadline:
            raise SearchTimeoutError
        cost = best[arc]
        for following, seconds in turns[arc]:
            reached = cost + seconds * per_second
            if following in last_costs and reached + last_costs[following] < goal_cost:
                goal_cost = reached + last_costs[following]
                goal_arc, goal_parent = following, arc
                heapq.heappush(queue, (goal_cost, GOAL))
            total = reached + costs[following]
            if total < best.get(following, math.inf):
                best[following] = total
                parents[following] = arc
                heapq.heappush(queue, (total + get_remaining(following), following))
    return Result(None, len(done))


def build_legs(
    graph: RoadGraph,
    origin: Snap,
    destination: Snap,
    parents: dict[int, int],
    goal_arc: int,
    goal_parent: int,
) -> tuple[Leg, ...]:
    arcs = [goal_arc]
    arc = goal_parent
    while arc != GOAL:
        arcs.append(arc)
        arc = parents.get(arc, GOAL)
    arcs.reverse()
    legs = []
    for position, arc in enumerate(arcs):
        start, end = 0.0, graph.pieces[arc >> 1].length_m
        if position == 0:
            start = get_offset(graph, origin, arc)
        if position == len(arcs) - 1:
            end = get_offset(graph, destination, arc)
        delay = dict(graph.turns[arcs[position - 1]])[arc] if position else 0.0
        legs.append(Leg(arc, start, end, delay))
    return tuple(legs)
