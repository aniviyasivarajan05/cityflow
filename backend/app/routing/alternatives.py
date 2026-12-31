"""Looks for routes that are good and differ from each other.

Roads of a found route become more expensive, and the search runs again. A new route is
kept if it is not much worse than the best and shares little of its length with the
routes already kept.
"""

import math
from collections import defaultdict

from app.routing.graph import RoadGraph, Snap
from app.routing.search import Path, search
from app.routing.weights import Weights

# Greatest share of the shorter route that two routes may have in common
OVERLAP_LIMIT = 0.6
# Greatest cost compared with the best route
COST_LIMIT = 1.4
# A part that leaves the best route may cost this much more than the part it replaces.
DETOUR_LIMIT = 1.8
PENALTY = 1.4
ATTEMPTS = 8


def measure_segments(graph: RoadGraph, path: Path) -> dict[int, float]:
    """Metres of each segment that a route uses, in any direction."""
    lengths: dict[int, float] = defaultdict(float)
    for leg in path.legs:
        lengths[graph.pieces[leg.arc >> 1].segment] += leg.length_m
    return lengths


def get_overlap(graph: RoadGraph, one: Path, other: Path) -> float:
    """Shared length as a share of the shorter route."""
    first, second = (measure_segments(graph, path) for path in (one, other))
    shared = sum(min(length, second.get(key, 0)) for key, length in first.items())
    shorter = min(sum(first.values()), sum(second.values()))
    return shared / shorter if shorter else 1.0


def get_cost(graph: RoadGraph, weights: Weights, path: Path) -> float:
    return math.fsum(get_leg_costs(graph, weights, path))


def get_leg_costs(graph: RoadGraph, weights: Weights, path: Path) -> list[float]:
    return [
        leg.delay_seconds * weights.per_second
        + weights.arcs[leg.arc]
        * leg.length_m
        / graph.pieces[leg.arc >> 1].length_m
        for leg in path.legs
    ]


def has_needless_detour(
    graph: RoadGraph, weights: Weights, best: Path, path: Path
) -> bool:
    """Whether the route leaves the best one and comes back at too high a cost."""
    places = {leg.arc: index for index, leg in enumerate(best.legs)}
    usual, own = (get_leg_costs(graph, weights, route) for route in (best, path))
    left_at: tuple[int, int] | None = None
    for index, leg in enumerate(path.legs):
        place = places.get(leg.arc)
        if place is None:
            continue
        if left_at and index - left_at[0] > 1 and place > left_at[1]:
            replaced = sum(usual[left_at[1] + 1 : place])
            if sum(own[left_at[0] + 1 : index]) > DETOUR_LIMIT * replaced:
                return True
        left_at = (index, place)
    return False


def uses_road_twice(path: Path) -> bool:
    pieces = [leg.arc >> 1 for leg in path.legs]
    return len(set(pieces)) < len(pieces)


def find_alternatives(
    graph: RoadGraph,
    weights: Weights,
    origin: Snap,
    destination: Snap,
    best: Path,
    count: int,
    deadline: float = math.inf,
) -> list[Path]:
    """Return up to `count` further routes, cheapest first."""
    kept: list[Path] = []
    raised = weights.arcs.copy()
    latest = best
    for _ in range(ATTEMPTS if count else 0):
        for piece in {leg.arc >> 1 for leg in latest.legs}:
            raised[2 * piece] *= PENALTY
            raised[2 * piece + 1] *= PENALTY
        changed = Weights(raised, weights.per_second, weights.per_metre)
        found = search(graph, changed, origin, destination, deadline=deadline).path
        if found is None:
            break
        latest = found
        cost = get_cost(graph, weights, found)
        if (
            cost <= COST_LIMIT * best.cost
            and not uses_road_twice(found)
            and all(
                get_overlap(graph, found, other) <= OVERLAP_LIMIT
                for other in (best, *kept)
            )
            and not has_needless_detour(graph, weights, best, found)
        ):
            kept.append(Path(found.legs, cost))
            if len(kept) == count:
                break
    return sorted(kept, key=lambda path: path.cost)
