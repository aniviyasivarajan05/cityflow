"""Writes the results of the road network as a readable report."""

import json
from collections.abc import Iterable
from typing import Any

import pyarrow.parquet as pq

from data_pipeline.config import NetworkPaths

SOURCE_LABELS = {
    "name": "Name",
    "oneway": "Direction",
    "lanes": "Lanes",
    "speed": "Speed limit",
    "bridge": "Bridge",
}
REASON_LABELS = {
    "one_direction_only": "Can only be entered or only be left",
    "not_connected": "Not connected with the main part",
}


def make_table(header: Iterable[str], rows: Iterable[Iterable[Any]]) -> str:
    header = list(header)
    lines = [header, ["---"] * len(header), *rows]
    return "\n".join(f"| {' | '.join(map(str, line))} |" for line in lines)


def write_report(results: dict[str, Any], paths: NetworkPaths) -> None:
    area, extract, summary = results["area"], results["extract"], results["summary"]
    routing, excluded = summary["routing"], summary["excluded"]
    important = pq.read_table(
        paths.junctions, filters=[("importance_rank", ">", 0)]
    ).to_pylist()
    important.sort(key=lambda row: row["importance_rank"])
    sections = [
        f"# Road network of {area['city']}",
        f"Roads within {area['radius_km']:g} km of {area['latitude']}, "
        f"{area['longitude']}. {results['source']['attribution']}, "
        f"{results['source']['licence']}. Data from {extract['data_date']}, "
        f"SHA-256 `{extract['sha256']}`.",
        "## Network",
        make_table(
            ("Measure", "Value"),
            [
                ("Junctions", f"{summary['junctions']:,}"),
                ("Dead ends", f"{summary['dead_ends']:,}"),
                ("Points where only attributes change", f"{summary['connectors']:,}"),
                ("Points beyond the radius", f"{summary['boundary_points']:,}"),
                ("Segments", f"{summary['segments']:,}"),
                ("Length", f"{summary['length_km']:,.1f} km"),
                ("One-way length", f"{summary['oneway_length_km']:,.1f} km"),
                ("Routing network", f"{routing['length_km']:,.1f} km"),
            ],
        ),
        "## Length by road class",
        make_table(
            ("Class", "Segments", "Length", "Assumed speed", "Segments with mapped limit"),
            [
                (
                    f"`{row['road_class']}`",
                    f"{row['segments']:,}",
                    f"{row['length_km']:,.1f} km",
                    f"{row['assumed_speed_kmh']} km/h",
                    f"{row['mapped_speed_segments']:,}",
                )
                for row in summary["classes"]
            ],
        ),
        "## Mapped values",
        "Share of the road length with a value in OpenStreetMap. All other lanes, "
        "directions, speeds and bridges are assumed.",
        make_table(
            ("Value", "Mapped"),
            [
                (SOURCE_LABELS[name], f"{100 * row['mapped_length_share']:.1f}%")
                for name, row in summary["sources"].items()
            ],
        ),
        "## Excluded from routing",
        make_table(
            ("Reason", "Segments", "Length"),
            [
                (REASON_LABELS[name], row["segments"], f"{row['length_km']:.1f} km")
                for name, row in excluded["reasons"].items()
            ],
        ),
        "Roads left out before the graph was built:",
        make_table(
            ("Reason", "Roads", "Length"),
            [
                (name, row["roads"], f"{row['length_km']:.1f} km")
                for name, row in excluded["roads_left_out"].items()
            ],
        ),
        "## Important junctions",
        "Share of the fastest routes between all places that pass through a junction. "
        "This measures the structure of the network and not traffic volume.",
        make_table(
            ("Rank", "Junction", "Share of routes"),
            [
                (
                    row["importance_rank"],
                    row["name"] or ", ".join(json.loads(row["roads"])) or "No name",
                    f"{100 * row['betweenness']:.1f}%",
                )
                for row in important
            ],
        ),
        "## Checks",
        make_table(
            ("Check", "Level", "Result"),
            [(f["check"], f["level"], f["message"]) for f in summary["findings"]],
        ),
    ]
    paths.report.write_text("\n\n".join(sections) + "\n", encoding="utf-8")
