"""Stores the road network as Parquet and in PostGIS."""

import json
from dataclasses import asdict
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import shapely
from psycopg import Cursor, sql
from sqlalchemy import Engine

from data_pipeline.config import NetworkPaths
from data_pipeline.errors import PipelineError
from data_pipeline.network.graph import Network
from data_pipeline.network.rules import DrivingRules
from data_pipeline.storage.postgres import open_transaction, sync_rows

# Greatest difference between the calculated length and that of PostGIS
LENGTH_TOLERANCE = 0.0001

SAVE_NETWORK = """
INSERT INTO network.networks AS n (
    city, centre, radius_km, source, data_date, downloaded_at, sha256, results
) VALUES (
    %(city)s, ST_SetSRID(ST_MakePoint(%(longitude)s, %(latitude)s), 4326), %(radius_km)s,
    %(source)s, %(data_date)s, %(downloaded_at)s, %(sha256)s, %(results)s
)
ON CONFLICT (city) DO UPDATE SET
    centre = excluded.centre, radius_km = excluded.radius_km, source = excluded.source,
    data_date = excluded.data_date, downloaded_at = excluded.downloaded_at,
    sha256 = excluded.sha256, results = excluded.results, loaded_at = now()
RETURNING id
"""
COMPARE_LENGTHS = """
SELECT sum(length_m), sum(ST_Length(path::geography))
FROM network.segments WHERE network_id = %(source)s
"""


POINT_COLUMNS = pa.schema(
    [
        ("id", pa.int64()),
        ("osm_node_id", pa.int64()),
        ("kind", pa.string()),
        ("access", pa.string()),
        ("junction_id", pa.int64()),
        ("segment_id", pa.int64()),
        ("tags", pa.string()),
        ("location", pa.string()),
    ]
)
RESTRICTION_COLUMNS = pa.schema(
    [
        ("id", pa.int64()),
        ("kind", pa.string()),
        ("junction_id", pa.int64()),
        ("from_way_id", pa.int64()),
        ("to_way_id", pa.int64()),
        ("problem", pa.string()),
    ]
)


def to_wkb(geometry: shapely.Geometry) -> str:
    return shapely.to_wkb(
        shapely.set_srid(geometry, 4326), hex=True, include_srid=True
    )


def write_network(
    network: Network, rules: DrivingRules, results: dict[str, Any], paths: NetworkPaths
) -> None:
    junctions = [
        {
            "id": j.id,
            "osm_node_id": j.osm_node_id,
            "kind": j.kind,
            "degree": j.degree,
            "name": j.name,
            "roads": json.dumps(j.roads, ensure_ascii=False),
            "routable": j.routable,
            "betweenness": j.betweenness,
            "importance_rank": j.importance_rank,
            "location": to_wkb(shapely.Point(j.longitude, j.latitude)),
        }
        for j in sorted(network.junctions.values(), key=lambda junction: junction.id)
    ]
    segments = []
    for s in sorted(network.segments, key=lambda segment: segment.id):
        attributes = asdict(s.attributes)
        for name in ("reversed", "invalid"):
            del attributes[name]
        segments.append(
            {
                "id": s.id,
                "osm_way_id": s.osm_way_id,
                "start_id": s.start,
                "end_id": s.end,
                **attributes,
                "level": s.level,
                "length_m": round(s.length_m, 3),
                "routable": s.routable,
                "path": to_wkb(shapely.LineString(s.points)),
            }
        )
    points = [
        {
            "id": p.id,
            "osm_node_id": p.osm_node_id,
            "kind": p.kind,
            "access": p.access,
            "junction_id": p.junction_id,
            "segment_id": p.segment_id,
            "tags": json.dumps(p.tags, ensure_ascii=False, sort_keys=True),
            "location": to_wkb(shapely.Point(p.longitude, p.latitude)),
        }
        for p in rules.points
    ]
    restrictions = [asdict(restriction) for restriction in rules.restrictions]
    paths.processed.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(junctions), paths.junctions)
    pq.write_table(pa.Table.from_pylist(segments), paths.segments)
    # The columns are stated because these lists can be empty.
    pq.write_table(pa.Table.from_pylist(points, POINT_COLUMNS), paths.road_points)
    pq.write_table(
        pa.Table.from_pylist(restrictions, RESTRICTION_COLUMNS), paths.turn_restrictions
    )
    # Written last, so an interrupted run leaves no complete result.
    paths.results.write_text(
        json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def read_results(paths: NetworkPaths) -> dict[str, Any]:
    try:
        return json.loads(paths.results.read_text(encoding="utf-8"))
    except OSError as exc:
        raise PipelineError(
            "There is no road network. Run `network build` first."
        ) from exc


def save_network(cursor: Cursor, results: dict[str, Any]) -> int:
    details = results["extract"]
    cursor.execute(
        SAVE_NETWORK,
        {
            **results["area"],
            "source": json.dumps(results["source"]),
            "data_date": details["data_date"],
            "downloaded_at": details["downloaded_at"],
            "sha256": details["sha256"],
            "results": json.dumps(results["summary"]),
        },
    )
    row = cursor.fetchone()
    assert row is not None
    return row[0]


def load_network(paths: NetworkPaths, engine: Engine | None = None) -> dict[str, int]:
    """Bring the database in line with the files, all or nothing."""
    results = read_results(paths)
    counts: dict[str, int] = {}
    with open_transaction(engine) as cursor:
        network = save_network(cursor, results)
        changed = 0
        for name, path in (
            ("junctions", paths.junctions),
            ("segments", paths.segments),
            ("road_points", paths.road_points),
            ("turn_restrictions", paths.turn_restrictions),
        ):
            if not path.exists():
                raise PipelineError("The network is incomplete. Run `network build` first.")
            rows = pq.read_table(path)
            owner = pa.array([network] * rows.num_rows, pa.int32())
            counts[name], changes = sync_rows(
                cursor,
                sql.Identifier("network", name),
                f"new_{name}",
                ("network_id", "id"),
                rows.add_column(0, "network_id", owner),
                sql.SQL("t.network_id = %(source)s"),
                network,
            )
            changed += changes
        cursor.execute(COMPARE_LENGTHS, {"source": network})
        stored, measured = cursor.fetchone() or (0, 0)
        if abs(stored - measured) > LENGTH_TOLERANCE * measured:
            raise PipelineError(
                f"The lengths add up to {stored:.0f} m, but PostGIS measures {measured:.0f} m"
            )
    return counts | {"changed_rows": changed}
