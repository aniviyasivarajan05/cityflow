"""Keeps the scenarios of the Digital Twin in PostgreSQL."""

import json
from collections.abc import Sequence
from dataclasses import asdict
from typing import Any

import pandas as pd
import pyarrow as pa
from psycopg import Cursor
from sqlalchemy import Engine

from data_pipeline.storage.postgres import copy_table, create_database_engine, open_transaction
from simulation.closures import ScenarioRunner
from simulation.errors import SimulationError
from simulation.scenarios import (
    Scenario,
    check_scenario,
    describe_graph,
    list_examples,
)
from simulation.state import read_json
from simulation.storage import FIND_VERSION, find_network
from simulation.sumo import get_version

SAVE_SETTINGS = """
INSERT INTO simulation.twin_settings AS t (
    network_id, network_sha256, version, settings, graph
) VALUES (%(network)s, %(sha256)s, %(version)s, %(settings)s, %(graph)s)
ON CONFLICT (network_id) DO UPDATE SET
    network_sha256 = excluded.network_sha256, version = excluded.version,
    settings = excluded.settings, graph = excluded.graph, loaded_at = now()
WHERE (t.network_sha256, t.version, t.settings, t.graph) IS DISTINCT FROM (
    excluded.network_sha256, excluded.version, excluded.settings, excluded.graph)
"""
COLUMNS = (
    "name",
    "closures",
    "closure_start",
    "closure_end",
    "window_start",
    "window_end",
    "level",
)
ADD_EXAMPLE = f"""
INSERT INTO simulation.scenarios (network_id, version, example, {", ".join(COLUMNS)})
VALUES (%(network)s, %(version)s, true, {", ".join(f"%({name})s" for name in COLUMNS)})
ON CONFLICT DO NOTHING
"""
# Scenarios that were running when the worker ended start again, but not endlessly.
MOST_ATTEMPTS = 2
RECOVER = """
UPDATE simulation.scenarios SET
    state = CASE WHEN cancel_requested THEN 'cancelled'
        WHEN attempts >= %(most)s THEN 'failed' ELSE 'queued' END,
    error = CASE WHEN NOT cancel_requested AND attempts >= %(most)s
        THEN 'The worker ended repeatedly while it ran this scenario' END,
    finished_at = CASE WHEN cancel_requested OR attempts >= %(most)s THEN now() END,
    progress = 0, step = NULL
WHERE state = 'running'
RETURNING id::text, state
"""
LIST_QUEUED = """
SELECT id::text FROM simulation.scenarios WHERE state = 'queued' ORDER BY created_at, id
"""
CLAIM = f"""
UPDATE simulation.scenarios SET state = 'running', started_at = now(), attempts = attempts + 1,
    progress = 0, step = 'Preparing the trips'
WHERE id = %(id)s AND state = 'queued'
RETURNING version, {", ".join(COLUMNS)}
"""
RELEASE = """
UPDATE simulation.scenarios SET state = 'queued', attempts = attempts - 1, progress = 0,
    step = NULL, started_at = NULL
WHERE id = %(id)s AND state = 'running' AND NOT cancel_requested
"""
REPORT = """
UPDATE simulation.scenarios SET progress = %(progress)s, step = %(step)s
WHERE id = %(id)s AND state = 'running' AND NOT cancel_requested
"""
FINISH = """
UPDATE simulation.scenarios SET state = 'finished', finished_at = now(), progress = 1,
    step = NULL, seconds = %(seconds)s, baseline_reused = %(reused)s, results = %(results)s
WHERE id = %(id)s AND state = 'running' AND NOT cancel_requested
"""
# The new result takes the place of the same scenario with earlier roads or settings.
REMOVE_EARLIER = """
DELETE FROM simulation.scenarios o USING simulation.scenarios n
WHERE n.id = %(id)s AND o.network_id = n.network_id AND o.version <> n.version
    AND (o.closures, o.closure_start, o.closure_end, o.window_start, o.window_end, o.level)
    = (n.closures, n.closure_start, n.closure_end, n.window_start, n.window_end, n.level)
    AND o.state NOT IN ('queued', 'running')
"""
END = """
UPDATE simulation.scenarios SET state = %(state)s, error = %(error)s, finished_at = now(),
    step = NULL
WHERE id = %(id)s AND state = 'running'
"""


class ScenarioStore:
    """Every change is committed at once, so the page and a restarted worker see it."""

    def __init__(self, engine: Engine | None = None) -> None:
        self.engine = engine or create_database_engine()

    def migrate(self) -> None:
        with open_transaction(self.engine):
            pass

    def execute(self, statement: str, values: dict[str, Any] | None = None) -> list[tuple]:
        with self.engine.begin() as connection, connection.connection.cursor() as cursor:
            cursor.execute(statement, values)
            return cursor.fetchall() if cursor.description else [(cursor.rowcount,)]

    def check_weekday(self, runner: ScenarioRunner) -> None:
        """Stop unless the City Traffic page shows the same roads and assumptions."""
        rows = self.execute(FIND_VERSION, {"sha256": get_sha256(runner)})
        if not rows or rows[0][0] != runner.workflow.version:
            raise SimulationError(
                "The stored weekday belongs to other roads or assumptions. Repeat it with "
                "`python -m simulation run` first"
            )

    def save_settings(self, runner: ScenarioRunner) -> int:
        """Store what the API needs to check a scenario. Returns the number of changed rows."""
        with open_transaction(self.engine) as cursor:
            return save_settings(cursor, runner)

    def add_examples(self, runner: ScenarioRunner) -> int:
        """Queue the examples that have no result yet and return their number."""
        examples = list_examples(runner.settings, runner.workflow.matcher)
        known = [segment.id for segment in runner.workflow.study.segments]
        added = 0
        with open_transaction(self.engine) as cursor:
            network = find_network(cursor, get_sha256(runner))
            for scenario in examples:
                check_scenario(scenario, runner.settings, known)
                values = asdict(scenario) | {
                    "closures": json.dumps([asdict(closure) for closure in scenario.closures]),
                    "network": network,
                    "version": runner.version,
                }
                cursor.execute(ADD_EXAMPLE, values)
                added += cursor.rowcount
        return added

    def recover(self) -> dict[str, str]:
        """Put interrupted scenarios back into the queue. Returns their new states."""
        return dict(self.execute(RECOVER, {"most": MOST_ATTEMPTS}))

    def list_queued(self) -> list[str]:
        return [row[0] for row in self.execute(LIST_QUEUED)]

    def claim(self, number: str) -> tuple[str, Scenario] | None:
        """Mark a queued scenario as running. None if it is not waiting any more."""
        rows = self.execute(CLAIM, {"id": number})
        if not rows:
            return None
        version, *values = rows[0]
        return version, Scenario.from_dict(dict(zip(COLUMNS, values, strict=True)))

    def release(self, number: str) -> None:
        """Put a scenario back into the queue because the worker is stopped on purpose."""
        self.execute(RELEASE, {"id": number})

    def report(self, number: str, progress: float, step: str) -> bool:
        """Save the progress. False if the scenario was cancelled in the meantime."""
        values = {"id": number, "progress": min(max(progress, 0.0), 1.0), "step": step}
        return self.execute(REPORT, values)[0][0] == 1

    def finish(
        self,
        number: str,
        results: dict[str, Any],
        segments: pd.DataFrame,
        seconds: float,
        reused: bool,
    ) -> bool:
        """Store the comparison, all or nothing. False if the scenario was cancelled."""
        with self.engine.begin() as connection, connection.connection.cursor() as cursor:
            cursor.execute(
                FINISH,
                {
                    "id": number,
                    "results": json.dumps(results),
                    "seconds": round(seconds, 1),
                    "reused": reused,
                },
            )
            if not cursor.rowcount:
                return False
            save_segments(cursor, number, segments)
            cursor.execute(REMOVE_EARLIER, {"id": number})
            return True

    def end(self, number: str, state: str, error: str | None = None) -> None:
        self.execute(END, {"id": number, "state": state, "error": error})


def get_sha256(runner: ScenarioRunner) -> str:
    return read_json(runner.paths.network_results)["extract"]["sha256"]


def save_settings(cursor: Cursor, runner: ScenarioRunner) -> int:
    sha256, settings = get_sha256(runner), runner.settings
    content = {
        "program": f"Eclipse SUMO {get_version()}",
        "limits": settings.limits,
        "runs": settings.runs,
        "informed_share": runner.workflow.assumptions["routes.informed_share"],
        "levels": [
            {
                "key": level.key,
                "label": level.label,
                "description": level.description,
                "centre_trips": level.centre_trips,
            }
            for level in settings.levels.values()
        ],
    }
    cursor.execute(
        SAVE_SETTINGS,
        {
            "network": find_network(cursor, sha256),
            "sha256": sha256,
            "version": runner.version,
            "settings": json.dumps(content),
            "graph": json.dumps(describe_graph(runner.workflow.matcher)),
        },
    )
    return cursor.rowcount


def save_segments(cursor: Cursor, number: str, segments: pd.DataFrame) -> None:
    names: Sequence[str] = list(segments.columns)
    cursor.execute(
        "CREATE TEMP TABLE new_scenario_segments (LIKE simulation.scenario_segments) "
        "ON COMMIT DROP"
    )
    rows = segments.copy()
    rows.insert(0, "scenario_id", number)
    copy_table(cursor, "new_scenario_segments", pa.Table.from_pandas(rows, preserve_index=False))
    columns = ", ".join(["scenario_id", *names])
    cursor.execute(
        f"INSERT INTO simulation.scenario_segments ({columns}) "
        f"SELECT {columns} FROM new_scenario_segments"
    )
