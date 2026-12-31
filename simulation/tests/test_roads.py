from dataclasses import replace
from pathlib import Path

import pytest

from conftest import change, create_segment, place
from simulation.assumptions import Assumptions, read_assumptions
from simulation.errors import SimulationError
from simulation.matching import Matcher, read_network
from simulation.network import OsmWriter, StudyArea, StudySegment, convert, write_types
from simulation.roads import (
    LaneCorrection,
    correct_lanes,
    narrow_roads,
    read_corrections,
)
from simulation.stages import Workflow

CORRECTION = LaneCorrection(7, "Dual Road", 4, 2, 8, "For the test")


def create_road(number: int, **values: object) -> StudySegment:
    points = [place(0, 10 * number), place(100, 10 * number)]
    standard = {"lanes_assumed": True, "speed_assumed": True, "speed_kmh": 30.0}
    return create_segment(number, number, number + 1, points, **standard | values)


def test_the_listed_corrections_name_their_evidence() -> None:
    corrections, unclear = read_corrections()
    assert len(corrections) == 11
    assert len(unclear) == 2
    ways = {row.osm_way_id for row in corrections}
    for row in corrections:
        assert (row.mapped, row.corrected) == (4, 2)
        assert row.evidence
        assert row.opposite_way_id != row.osm_way_id
    # Every pair is corrected on both sides, except where the other side has no lanes mapped.
    assert [row.name for row in corrections if row.opposite_way_id not in ways] == ["TB Road"]


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("[[lanes]]\nosm_way_id = 1\n", "cannot be read"),
        ('[[unclear]]\nosm_way_id = 1\nname = ""\nmapped = 4\nreason = ""\n' * 2, "twice"),
        (
            '[[lanes]]\nosm_way_id = 1\nname = ""\nmapped = 2\ncorrected = 4\n'
            'opposite_way_id = 2\nevidence = ""\n',
            "only lower",
        ),
    ],
)
def test_wrong_corrections_are_refused(tmp_path: Path, content: str, message: str) -> None:
    path = tmp_path / "corrections.toml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(SimulationError, match=message):
        read_corrections(path)


def test_only_the_listed_carriageway_loses_lanes() -> None:
    values = {"oneway": True, "lanes": 4, "lanes_assumed": False}
    dual = replace(create_road(1, **values), osm_way_id=7)
    study = StudyArea([dual, create_road(2, **values)])
    corrected = correct_lanes(study, [CORRECTION])
    assert [segment.lanes for segment in corrected.segments] == [2, 4]
    # The stored roads stay as they are.
    assert [segment.lanes for segment in study.segments] == [4, 4]


@pytest.mark.parametrize("values", [{"lanes": 2}, {"oneway": False}, {"lanes_assumed": True}])
def test_a_correction_needs_the_mapped_values(values: dict[str, object]) -> None:
    road = create_road(1, **{"oneway": True, "lanes": 4, "lanes_assumed": False} | values)
    with pytest.raises(SimulationError, match="no longer mapped"):
        correct_lanes(StudyArea([replace(road, osm_way_id=7)]), [CORRECTION])


def test_only_minor_roads_without_mapped_values_change() -> None:
    roads = {
        "minor": create_road(1, road_class="unclassified"),
        "lane": create_road(2, road_class="tertiary", name="Temple Lane", speed_kmh=40.0),
        "mapped lanes": create_road(3, road_class="unclassified", lanes_assumed=False),
        "mapped speed": create_road(4, road_class="unclassified", speed_assumed=False),
        "residential": create_road(5, road_class="residential", lanes=1, speed_kmh=25.0),
        "main": create_road(6, road_class="tertiary", name="Lane End Road", speed_kmh=40.0),
        "one-way": create_road(7, road_class="unclassified", oneway=True, lanes=1),
    }
    study = narrow_roads(StudyArea(list(roads.values())), read_assumptions())
    found = {
        name: (segment.lane_width_m, segment.speed_kmh)
        for name, segment in zip(roads, study.segments, strict=True)
    }
    assert found == {
        "minor": (2.75, 25),
        "lane": (2.75, 25),
        "mapped lanes": (None, 30),
        "mapped speed": (2.75, 30),
        "residential": (None, 25),
        "main": (None, 40),
        "one-way": (None, 30),
    }


def test_a_narrow_road_keeps_a_lane_for_each_direction(
    tmp_path: Path, workflow: Workflow, assumptions: Assumptions
) -> None:
    """Vehicles can still meet, because each direction has a lane of its own."""
    study = workflow.study
    segments = [
        replace(segment, lane_width_m=2.75) if segment.id == 2001 else segment
        for segment in study.segments
    ]
    study = replace(study, segments=segments)
    writer = OsmWriter(study)
    writer.write(tmp_path / "area.osm.xml")
    heavy = assumptions["demand.heavy_vehicle_classes"]
    write_types(tmp_path / "types.xml", heavy, 3.5, 2.75)
    net = tmp_path / "area.net.xml"
    convert(tmp_path / "area.osm.xml", tmp_path / "types.xml", net, writer.gate_ends)
    matcher = Matcher(study, read_network(net))
    matches = matcher.by_segment[2001]
    assert {match.backward for match in matches} == {False, True}
    edges = [matcher.network.edges[match.edge] for match in matches]
    assert all(edge.lanes == 1 and "bus" in edge.vehicle_classes for edge in edges)
    text = net.read_text(encoding="utf-8")
    assert text.count('width="2.75"') >= 2


def test_corrections_can_be_switched_off(workflow: Workflow) -> None:
    off = change(workflow.assumptions, network__lane_corrections=False)
    other = Workflow(workflow.paths, workflow.network_paths, off)
    assert other.corrections[0] == []
