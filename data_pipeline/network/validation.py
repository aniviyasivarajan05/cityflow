"""Checks the finished graph. Conditions that make it unusable stop the pipeline."""

import math
from collections import defaultdict
from collections.abc import Iterable
from typing import Any

import numpy as np
import shapely
from shapely import STRtree

from data_pipeline.errors import PipelineError
from data_pipeline.network.graph import Network, Segment, measure
from data_pipeline.validation import Finding

SHORT_SEGMENT_M = 1
BLOCKING_BARRIERS = {"gate", "lift_gate", "swing_gate", "bollard", "block", "chain"}


def check_geometry(segments: list[Segment]) -> Finding:
    lines = [shapely.LineString(segment.points) for segment in segments]
    broken = [
        segment.id
        for segment, line in zip(segments, lines, strict=True)
        if not line.is_valid
        or not np.isfinite(segment.points).all()
        or segment.length_m <= 0
        # A road cannot be shorter than the straight line between its ends.
        or segment.length_m < measure([segment.points[0], segment.points[-1]]) - 0.001
    ]
    if broken:
        raise PipelineError(f"{len(broken)} segments have no valid shape: {broken[:5]}")
    short = sum(segment.length_m < SHORT_SEGMENT_M for segment in segments)
    longest = max(segment.length_m for segment in segments)
    return Finding(
        "geometry",
        "info",
        f"All {len(segments)} shapes are valid. {short} segments are shorter than "
        f"{SHORT_SEGMENT_M} m and the longest has {longest / 1000:.1f} km",
        {"short": short, "longest_m": round(longest)},
    )


def check_references(network: Network) -> Finding:
    used = {number for s in network.segments for number in (s.start, s.end)}
    ids = {segment.id for segment in network.segments}
    if used != set(network.junctions) or len(ids) != len(network.segments):
        raise PipelineError("Segments and junctions do not belong together")
    return Finding("references", "info", "Every segment joins two known junctions", {})


def check_duplicates(segments: list[Segment]) -> Finding:
    seen: dict[Any, list[int]] = defaultdict(list)
    for segment in segments:
        points = tuple(segment.points)
        seen[min(points, points[::-1]), segment.level].append(segment.id)
    repeated = [ids for ids in seen.values() if len(ids) > 1]
    return Finding(
        "duplicates",
        "warning" if repeated else "info",
        f"{len(repeated)} roads are mapped more than once",
        {"segments": repeated[:20]},
    )


def is_clockwise(segments: list[Segment]) -> bool:
    """Whether traffic turns clockwise around the middle of a roundabout."""
    points = np.array([point for segment in segments for point in segment.points])
    middle = (points.min(axis=0) + points.max(axis=0)) / 2
    turned = 0.0
    for segment in segments:
        x, y = (np.array(segment.points) - middle).T
        turned += float(np.unwrap(np.arctan2(y, x)) @ np.r_[-1, np.zeros(len(x) - 2), 1])
    return turned < 0


def check_roundabouts(segments: list[Segment], drive_on_left: bool) -> Finding:
    """Roundabouts run clockwise where traffic drives on the left."""
    parts: dict[int, list[Segment]] = {}
    for segment in (s for s in segments if s.attributes.roundabout):
        joined = [segment]
        for other in {id(p): p for n in (segment.start, segment.end) if (p := parts.get(n))}.values():
            joined += other
        for member in joined:
            parts[member.start] = parts[member.end] = joined
    roundabouts = list({id(part): part for part in parts.values()}.values())
    # Pieces of a roundabout at the edge of the area cannot be judged.
    wrong = [
        part[0].osm_way_id
        for part in roundabouts
        if sum(len(s.points) for s in part) > 3 and is_clockwise(part) != drive_on_left
    ]
    return Finding(
        "roundabouts",
        "warning" if wrong else "info",
        f"{len(roundabouts)} roundabouts, {len(wrong)} of them against the driving side",
        {"roundabouts": len(roundabouts), "wrong_direction_ways": wrong},
    )


def check_one_way_ends(network: Network) -> Finding:
    """Junctions that traffic can enter but not leave, or leave but not enter."""
    entering, leaving = set(), set()
    for segment in network.segments:
        leaving.add(segment.start)
        entering.add(segment.end)
        if not segment.attributes.oneway:
            leaving.add(segment.end)
            entering.add(segment.start)
    one_sided = sorted(
        network.junctions[number].osm_node_id
        for number in entering ^ leaving
        if network.junctions[number].kind != "boundary"
    )
    return Finding(
        "one_way_ends",
        "warning" if one_sided else "info",
        f"One-way roads end without a way on at {len(one_sided)} points inside the area",
        {"osm_nodes": one_sided[:50]},
    )


def check_crossings(segments: list[Segment]) -> Finding:
    """Roads that cross without a shared point, by whether their levels differ."""
    lines = np.array([shapely.LineString(segment.points) for segment in segments])
    first, second = STRtree(lines).query(lines, predicate="crosses")
    same, different = [], 0
    for a, b in zip(first[first < second], second[first < second], strict=True):
        one, other = segments[a], segments[b]
        if one.level != other.level:
            different += 1
        else:
            same.append([one.osm_way_id, other.osm_way_id])
    return Finding(
        "crossings",
        "warning" if same else "info",
        f"{different} crossings at different levels are kept apart. {len(same)} roads "
        "cross at the same level without a mapped junction and stay unconnected",
        {"different_levels": different, "unconnected": len(same), "ways": same[:50]},
    )


def check_tags(network: Network, elements: Iterable[dict[str, Any]]) -> Finding:
    invalid: dict[str, set[int]] = defaultdict(set)
    for segment in network.segments:
        for key in segment.attributes.invalid:
            invalid[key].add(segment.osm_way_id)
    counts = {key: len(ways) for key, ways in sorted(invalid.items())}
    gates = restrictions = 0
    for item in elements:
        tags = item.get("tags", {})
        if item["type"] == "relation":
            restrictions += 1
        elif item["type"] == "node" and tags.get("barrier") in BLOCKING_BARRIERS:
            gates += 1
    return Finding(
        "tags",
        "warning" if counts else "info",
        f"{sum(counts.values())} values are not plausible and are treated as missing. "
        f"{gates} gates and barriers and {restrictions} turn restrictions are mapped "
        "but not part of the graph",
        {
            "invalid_ways": counts,
            "barriers": gates,
            "turn_restrictions": restrictions,
        },
    )


def validate_network(
    network: Network, elements: list[dict[str, Any]], drive_on_left: bool
) -> list[Finding]:
    if not network.segments:
        raise PipelineError("The area contains no roads for motor vehicles")
    return [
        check_references(network),
        check_geometry(network.segments),
        check_duplicates(network.segments),
        check_roundabouts(network.segments, drive_on_left),
        check_one_way_ends(network),
        check_crossings(network.segments),
        check_tags(network, elements),
    ]
