"""Stores the results of a simulation in PostgreSQL, next to the road network."""

import json
from collections.abc import Callable, Sequence
from typing import Any

import pandas as pd
import pyarrow as pa
from psycopg import Cursor, sql
from sqlalchemy import Engine

from data_pipeline.storage.postgres import open_transaction, sync_rows
from simulation.assumptions import INTERVAL_MINUTES
from simulation.config import SimulationPaths
from simulation.errors import SimulationError
from simulation.state import read_json

FIND_NETWORK = "SELECT id FROM network.networks WHERE sha256 = %(sha256)s"
# Loading the same results again leaves the row alone.
SAVE_RUN = """
INSERT INTO simulation.runs AS r (
    network_id, network_sha256, version, program, start_minute, end_minute,
    interval_minutes, few_vehicles, assumptions, results
) VALUES (
    %(network_id)s, %(sha256)s, %(version)s, %(program)s, %(start)s, %(end)s,
    %(interval)s, %(few_vehicles)s, %(assumptions)s, %(results)s
)
ON CONFLICT (network_id) DO UPDATE SET
    network_sha256 = excluded.network_sha256, version = excluded.version,
    program = excluded.program, start_minute = excluded.start_minute,
    end_minute = excluded.end_minute, interval_minutes = excluded.interval_minutes,
    few_vehicles = excluded.few_vehicles, assumptions = excluded.assumptions,
    results = excluded.results, loaded_at = now()
WHERE (r.network_sha256, r.version, r.program, r.start_minute, r.end_minute,
    r.interval_minutes, r.few_vehicles, r.assumptions, r.results)
IS DISTINCT FROM (excluded.network_sha256, excluded.version, excluded.program,
    excluded.start_minute, excluded.end_minute, excluded.interval_minutes,
    excluded.few_vehicles, excluded.assumptions, excluded.results)
"""
FIND_VERSION = """
SELECT r.version FROM simulation.runs r
JOIN network.networks n ON n.id = r.network_id AND n.sha256 = r.network_sha256
WHERE n.sha256 = %(sha256)s
"""
FIND_RUN = "SELECT id FROM simulation.runs WHERE network_id = %(network_id)s"
SEED_COLUMNS = [
    "seed",
    "requested",
    "inserted",
    "never_entered",
    "unfinished",
    "teleported",
    "collisions",
    "gridlock_minutes",
    "wall_seconds",
]
# Kept in columns of their own
SEPARATE = ("version", "sumo_version", "assumptions", "start_minute", "end_minute")


def find_network(cursor: Cursor, sha256: str) -> int:
    cursor.execute(FIND_NETWORK, {"sha256": sha256})
    row = cursor.fetchone()
    if row is None:
        raise SimulationError(
            "The database does not hold the road network of this simulation. Load it with "
            "`python -m data_pipeline network load`"
        )
    return row[0]


def save_run(cursor: Cursor, summary: dict[str, Any]) -> tuple[int, int, int]:
    """Return the ids of the run and of its network, and the number of changed rows."""
    sha256 = summary["network"]["extract"]["sha256"]
    network = find_network(cursor, sha256)
    results = {name: value for name, value in summary.items() if name not in SEPARATE}
    cursor.execute(
        SAVE_RUN,
        {
            "network_id": network,
            "sha256": sha256,
            "version": summary["version"],
            "program": f"Eclipse SUMO {summary['sumo_version']}",
            "start": summary["start_minute"],
            "end": summary["end_minute"],
            "interval": INTERVAL_MINUTES,
            "few_vehicles": summary["few_vehicles"],
            "assumptions": json.dumps(summary["assumptions"]),
            "results": json.dumps(results),
        },
    )
    changed = cursor.rowcount
    cursor.execute(FIND_RUN, {"network_id": network})
    row = cursor.fetchone()
    assert row is not None
    return row[0], network, changed


def read_rows(paths: SimulationPaths, network: int, summary: dict[str, Any]) -> dict:
    """The rows of each table with its keys, parents first."""
    try:
        segments = pd.read_parquet(paths.segments)
        intervals = pd.read_parquet(paths.intervals)
        area = pd.read_parquet(paths.network_intervals)
    except FileNotFoundError as exc:
        raise SimulationError("The results are incomplete. Run the summarise stage") from exc
    segments.insert(0, "network_id", network)
    return {
        "seed_runs": (("seed",), pd.DataFrame(summary["seeds"])[SEED_COLUMNS]),
        "segments": (("segment_id",), segments),
        "segment_intervals": (
            ("minute", "segment_id"),
            intervals.drop(columns="enough_vehicles"),
        ),
        "network_intervals": (("minute",), area),
    }


def sync(
    cursor: Cursor, name: str, keys: Sequence[str], rows: pd.DataFrame, run: int
) -> tuple[int, int]:
    rows = rows.copy()
    rows.insert(0, "run_id", run)
    return sync_rows(
        cursor,
        sql.Identifier("simulation", name),
        f"new_{name}",
        ("run_id", *keys),
        pa.Table.from_pandas(rows, preserve_index=False),
        sql.SQL("t.run_id = %(source)s"),
        run,
    )


def load_results(
    paths: SimulationPaths,
    engine: Engine | None = None,
    also: Callable[[Cursor], int] | None = None,
) -> dict[str, int]:
    """Bring the database in line with the files, all or nothing.

    `also` changes other tables in the same transaction and returns the number of rows.
    """
    summary = read_json(paths.summary)
    counts = {}
    with open_transaction(engine) as cursor:
        run, network, changed = save_run(cursor, summary)
        for name, (keys, rows) in read_rows(paths, network, summary).items():
            counts[name], changes = sync(cursor, name, keys, rows, run)
            changed += changes
        if also is not None:
            changed += also(cursor)
    return counts | {"changed_rows": changed}
