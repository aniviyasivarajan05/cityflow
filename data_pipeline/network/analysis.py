"""Describes the network: lengths, sources of the values and important junctions."""

import math
import os
from collections import Counter, defaultdict
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from typing import Any

import igraph
import numpy as np

from data_pipeline.network.attributes import ASSUMED_SPEED_KMH
from data_pipeline.network.graph import (
    Junction,
    Network,
    Segment,
    build_igraph,
    get_degree_lengths,
)
from data_pipeline.network.overpass import ROAD_CLASSES

IMPORTANT_JUNCTIONS = 20
# Neighbouring junctions on one road have almost equal values. Only the highest within
# this distance is listed, so that the list shows different places.
IMPORTANT_SPACING_M = 500
# Smaller networks are finished before the processes have started.
PARALLEL_FROM_PLACES = 2000
PROCESSES = min(4, os.cpu_count() or 1)


def count_routes(graph: igraph.Graph, sources: list[int], targets: list[int]) -> np.ndarray:
    return np.array(
        graph.betweenness(
            directed=True, weights="seconds", sources=sources, targets=targets
        )
    )


def count_all_routes(graph: igraph.Graph, places: list[int]) -> np.ndarray:
    """Add up the routes from separate groups of places, calculated in parallel."""
    if len(places) < PARALLEL_FROM_PLACES:
        return count_routes(graph, places, places)
    groups = [places[start::PROCESSES] for start in range(PROCESSES)]
    with ProcessPoolExecutor(PROCESSES) as pool:
        return sum(pool.map(partial(count_routes, graph, targets=places), groups))


def calculate_betweenness(network: Network) -> int:
    """Set the share of fastest routes that pass through each junction.

    Routes run between all junctions, dead ends and edges of the main part. Points where
    only an attribute changes are not places, so they are neither start nor destination.
    Returns the number of these places.
    """
    main = [number for number, junction in network.junctions.items() if junction.routable]
    graph, numbers = build_igraph(main, [s for s in network.segments if s.routable])
    places = [
        index
        for index, number in enumerate(numbers)
        if network.junctions[number].kind != "connector"
    ]
    pairs = (len(places) - 1) * (len(places) - 2)
    if pairs <= 0:
        return len(places)
    values = count_all_routes(graph, places)
    for index in places:
        network.junctions[numbers[index]].betweenness = float(values[index] / pairs)
    return len(places)


def get_distance(one: Junction, other: Junction) -> float:
    east, north = get_degree_lengths((one.latitude + other.latitude) / 2)
    return math.hypot(
        (one.longitude - other.longitude) * east, (one.latitude - other.latitude) * north
    )


def rank_junctions(network: Network, spacing_m: float = IMPORTANT_SPACING_M) -> None:
    candidates = sorted(
        (j for j in network.junctions.values() if j.kind == "junction" and j.betweenness),
        key=lambda junction: (-(junction.betweenness or 0), junction.id),
    )
    chosen: list[Junction] = []
    for junction in candidates:
        if all(get_distance(junction, other) >= spacing_m for other in chosen):
            chosen.append(junction)
            junction.importance_rank = len(chosen)
            if len(chosen) == IMPORTANT_JUNCTIONS:
                break


def summarise_sources(segments: list[Segment]) -> dict[str, dict[str, Any]]:
    """Share of each value that is mapped in OpenStreetMap, by length and by segment."""
    checks: dict[str, Callable[[Segment], bool]] = {
        "name": lambda s: s.attributes.name is not None,
        "oneway": lambda s: not s.attributes.oneway_assumed,
        "lanes": lambda s: not s.attributes.lanes_assumed,
        "speed": lambda s: not s.attributes.speed_assumed,
        "bridge": lambda s: not s.attributes.bridge_assumed,
    }
    total = sum(segment.length_m for segment in segments)
    result = {}
    for name, is_mapped in checks.items():
        mapped = [segment for segment in segments if is_mapped(segment)]
        result[name] = {
            "mapped_segments": len(mapped),
            "mapped_share": len(mapped) / len(segments),
            "mapped_length_share": sum(s.length_m for s in mapped) / total,
        }
    return result


def summarise_exclusions(network: Network, parts: list[set[int]]) -> dict[str, Any]:
    """What is stored but not part of the routing network, and why."""
    graph, numbers = build_igraph(network.junctions, network.segments)
    connected: dict[int, int] = {}
    for part, members in enumerate(graph.connected_components(mode="weak")):
        connected.update((numbers[index], part) for index in members)
    main = connected[min(parts[0])]
    lengths: dict[str, list[float]] = defaultdict(list)
    for segment in network.segments:
        if not segment.routable:
            reason = (
                "one_direction_only" if connected[segment.start] == main else "not_connected"
            )
            lengths[reason].append(segment.length_m)
    return {
        "segments": sum(map(len, lengths.values())),
        "length_km": sum(map(sum, lengths.values())) / 1000,
        "junctions": sum(not j.routable for j in network.junctions.values()),
        "separate_parts": len(set(connected.values())) - 1,
        "reasons": {
            reason: {"segments": len(values), "length_km": sum(values) / 1000}
            for reason, values in sorted(lengths.items())
        },
        "roads_left_out": {
            reason: {"roads": count, "length_km": length / 1000}
            for reason, (count, length) in sorted(network.left_out.items())
        },
    }


def summarise_network(network: Network, parts: list[set[int]], places: int) -> dict[str, Any]:
    segments = network.segments
    classes = []
    for road_class in ROAD_CLASSES:
        found = [s for s in segments if s.attributes.road_class == road_class]
        if found:
            classes.append(
                {
                    "road_class": road_class,
                    "road_group": found[0].attributes.road_group,
                    "segments": len(found),
                    "length_km": sum(s.length_m for s in found) / 1000,
                    "assumed_speed_kmh": ASSUMED_SPEED_KMH[road_class],
                    "mapped_speed_segments": sum(not s.attributes.speed_assumed for s in found),
                }
            )
    routable = [segment for segment in segments if segment.routable]
    kinds = Counter(junction.kind for junction in network.junctions.values())
    return {
        "junctions": kinds["junction"],
        "dead_ends": kinds["dead_end"],
        "connectors": kinds["connector"],
        "boundary_points": kinds["boundary"],
        "segments": len(segments),
        "length_km": sum(s.length_m for s in segments) / 1000,
        "oneway_length_km": sum(s.length_m for s in segments if s.attributes.oneway) / 1000,
        "bridges": sum(s.attributes.bridge for s in segments),
        "classes": classes,
        "sources": summarise_sources(segments),
        "routing": {
            "junctions": len(parts[0]),
            "segments": len(routable),
            "length_km": sum(s.length_m for s in routable) / 1000,
        },
        "excluded": summarise_exclusions(network, parts),
        "importance": {"places": places, "spacing_m": IMPORTANT_SPACING_M},
    }
