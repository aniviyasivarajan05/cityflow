"""Stores the comparison of signal plans in PostgreSQL, linked to the road network."""

import hashlib
import json
from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any

from psycopg import Cursor
from sqlalchemy import Engine

from data_pipeline.storage.postgres import open_transaction
from simulation.errors import SimulationError
from simulation.storage import find_network

if TYPE_CHECKING:
    from simulation.signal_study import SignalStudy

FIND_STUDY = """
SELECT content_sha256 FROM simulation.signal_studies WHERE network_id = %(network)s
"""
DELETE_STUDY = "DELETE FROM simulation.signal_studies WHERE network_id = %(network)s"
SAVE_STUDY = """
INSERT INTO simulation.signal_studies (
    network_id, network_sha256, simulation_version, version, content_sha256, program,
    generated_at, details
) VALUES (
    %(network)s, %(network_sha256)s, %(simulation_version)s, %(version)s, %(content)s,
    %(program)s, %(generated_at)s, %(details)s
) RETURNING id
"""
SAVE_JUNCTION = """
INSERT INTO simulation.signal_junctions VALUES (
    %(study)s, %(key)s, %(position)s, %(name)s, %(kind)s, %(reason)s,
    ST_SetSRID(ST_MakePoint(%(longitude)s, %(latitude)s), 4326), %(phases)s, %(approaches)s
)
"""
SAVE_PLAN = """
INSERT INTO simulation.signal_plans VALUES (
    %(study)s, %(junction)s, %(case)s, %(plan)s, %(timing)s, %(greens)s
)
"""
SAVE_AREA = """
INSERT INTO simulation.signal_area_results VALUES (
    %(study)s, %(case)s, %(scope)s, %(plan)s, %(verdict)s, %(results)s
)
"""
SAVE_APPROACH = """
INSERT INTO simulation.signal_approach_results VALUES (
    %(study)s, %(case)s, %(plan)s, %(junction)s, %(approach)s, %(results)s
)
"""


def get_checksum(results: Mapping[str, Any], details: Mapping[str, Any]) -> str:
    """The same for the same content, whenever it was written."""
    content = {name: value for name, value in results.items() if name != "generated_at"}
    text = json.dumps([content, details], sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()


def load_signals(
    results: Mapping[str, Any], study: "SignalStudy", engine: Engine | None = None
) -> int:
    """Replace the stored comparison unless it is the same. Returns the number of new rows."""
    if results["version"] != study.version:
        raise SimulationError(
            "The comparison belongs to other roads or settings. Repeat the signal commands first"
        )
    return save_signals(results, study.describe_settings(), engine)


def save_signals(
    results: Mapping[str, Any], settings: Mapping[str, Any], engine: Engine | None = None
) -> int:
    details = settings | {
        name: results[name] for name in ("inventory", "tuning", "minutes", "runs")
    }
    checksum = get_checksum(results, details)
    with open_transaction(engine) as cursor:
        network = find_network(cursor, results["network_sha256"])
        cursor.execute(FIND_STUDY, {"network": network})
        row = cursor.fetchone()
        if row is not None and row[0] == checksum:
            return 0
        cursor.execute(DELETE_STUDY, {"network": network})
        cursor.execute(
            SAVE_STUDY,
            {
                "network": network,
                "network_sha256": results["network_sha256"],
                "simulation_version": results["simulation_version"],
                "version": results["version"],
                "content": checksum,
                "program": f"Eclipse SUMO {results['sumo_version']}",
                "generated_at": results["generated_at"],
                "details": json.dumps(details),
            },
        )
        found = cursor.fetchone()
        assert found is not None
        return 1 + sum(
            save_rows(cursor, statement, found[0], rows)
            for statement, rows in (
                (SAVE_JUNCTION, list_junctions(results)),
                (SAVE_PLAN, list_plans(results)),
                (SAVE_AREA, list_area(results)),
                (SAVE_APPROACH, list_approaches(results)),
            )
        )


def save_rows(
    cursor: Cursor, statement: str, study: int, rows: Iterable[Mapping[str, Any]]
) -> int:
    count = 0
    for row in rows:
        values = {
            name: json.dumps(value) if isinstance(value, dict | list) else value
            for name, value in row.items()
        }
        cursor.execute(statement, values | {"study": study})
        count += 1
    return count


def list_junctions(results: Mapping[str, Any]) -> Iterable[dict[str, Any]]:
    for position, junction in enumerate(results["junctions"]):
        yield junction | {"position": position}


def list_plans(results: Mapping[str, Any]) -> Iterable[dict[str, Any]]:
    for case, junctions in results["plans"].items():
        for junction, plans in junctions.items():
            for plan, timing in plans.items():
                yield {
                    "junction": junction,
                    "case": case,
                    "plan": plan,
                    "timing": timing,
                    "greens": results["greens"][case][junction][plan],
                }


def list_area(results: Mapping[str, Any]) -> Iterable[dict[str, Any]]:
    for row in results["comparisons"]:
        content = {name: row[name] for name in ("area", "seeds", "against")}
        keys = ("case", "scope", "plan", "verdict")
        yield {name: row[name] for name in keys} | {"results": content}


def list_approaches(results: Mapping[str, Any]) -> Iterable[dict[str, Any]]:
    for row in results["comparisons"]:
        for approach in row["approaches"]:
            yield {
                "case": row["case"],
                "plan": row["plan"],
                "junction": approach["junction"],
                "approach": approach["approach"],
                "results": {
                    name: value
                    for name, value in approach.items()
                    if name not in ("junction", "approach")
                },
            }
