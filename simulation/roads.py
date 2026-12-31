"""Adjusts the stored roads to the assumptions of the simulation. The source stays unchanged."""

import tomllib
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path

from simulation.assumptions import Assumptions
from simulation.errors import SimulationError
from simulation.network import StudyArea, StudySegment

CORRECTIONS_FILE = Path(__file__).with_name("road_corrections.toml")


@dataclass(frozen=True)
class LaneCorrection:
    """A one-way carriageway whose mapped number of lanes counts both directions."""

    osm_way_id: int
    name: str
    mapped: int
    corrected: int
    opposite_way_id: int
    evidence: str


@dataclass(frozen=True)
class UnclearLanes:
    osm_way_id: int
    name: str
    mapped: int
    reason: str


def read_corrections(
    path: Path = CORRECTIONS_FILE,
) -> tuple[list[LaneCorrection], list[UnclearLanes]]:
    try:
        content = tomllib.loads(path.read_text(encoding="utf-8"))
        corrections = [LaneCorrection(**row) for row in content.get("lanes", [])]
        unclear = [UnclearLanes(**row) for row in content.get("unclear", [])]
    except (OSError, TypeError, tomllib.TOMLDecodeError) as exc:
        raise SimulationError(f"{path.name} cannot be read: {exc}") from exc
    ways = [row.osm_way_id for row in (*corrections, *unclear)]
    if len(set(ways)) != len(ways):
        raise SimulationError(f"{path.name} lists a road twice")
    if any(not 1 <= row.corrected < row.mapped for row in corrections):
        raise SimulationError(f"{path.name} may only lower a number of lanes")
    return corrections, unclear


def correct_lanes(study: StudyArea, corrections: Iterable[LaneCorrection]) -> StudyArea:
    """Lower the lanes of the listed roads. Stops if the source no longer fits the list."""
    known = {row.osm_way_id: row for row in corrections}

    def correct(segment: StudySegment) -> StudySegment:
        row = known.get(segment.osm_way_id)
        if row is None:
            return segment
        if segment.lanes_assumed or not segment.oneway or segment.lanes != row.mapped:
            raise SimulationError(
                f"Way {row.osm_way_id} ({row.name}) is no longer mapped as one-way with "
                f"{row.mapped} lanes. Check its entry in {CORRECTIONS_FILE.name}"
            )
        return replace(segment, lanes=row.corrected)

    return replace(study, segments=[correct(segment) for segment in study.segments])


def is_narrow(segment: StudySegment, classes: Iterable[str], ending: str) -> bool:
    """A two-way road that got two lanes only by the assumption for its class."""
    if segment.oneway or not segment.lanes_assumed or segment.lanes != 2:
        return False
    named = segment.name is not None and segment.name.casefold().split()[-1:] == [ending]
    return named or segment.road_class in classes


def narrow_roads(study: StudyArea, assumptions: Assumptions) -> StudyArea:
    """Use the assumed widths and speeds of minor roads where nothing is mapped."""
    roads = assumptions["network.narrow_roads"]
    speeds = assumptions["network.minor_road_speeds_kmh"]

    def adjust(segment: StudySegment) -> StudySegment:
        narrow = is_narrow(segment, roads["classes"], roads["name_ending"])
        if narrow:
            segment = replace(segment, lane_width_m=roads["lane_width_m"])
        speed = speeds["narrow"] if narrow else speeds.get(segment.road_class)
        if speed is not None and segment.speed_assumed and not segment.oneway:
            segment = replace(segment, speed_kmh=min(speed, segment.speed_kmh))
        return segment

    return replace(study, segments=[adjust(segment) for segment in study.segments])
