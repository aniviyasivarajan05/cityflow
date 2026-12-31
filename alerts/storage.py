"""Stores the alerts in PostgreSQL. A repeated load neither adds alerts nor resets a status."""

import json
from collections.abc import Sequence
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from psycopg import Cursor
from sqlalchemy import Engine

from alerts.config import HISTORICAL, SIMULATED, AlertPaths
from alerts.errors import AlertsError
from data_pipeline import dataset
from data_pipeline.storage.postgres import open_transaction
from forecasting.state import read_json

DIRECTIONS = {"N": "north", "S": "south", "E": "east", "W": "west"}
CONTENT = (
    "kind",
    "severity",
    "level",
    "started_at",
    "detected_at",
    "ended_at",
    "simulated_day",
    "start_minute",
    "detected_minute",
    "end_minute",
    "place",
    "location",
    "places",
    "reason",
    "figures",
    "series",
)
SAVE_SOURCE = """
INSERT INTO alerts.sources AS s (source, version, details)
VALUES (%(source)s, %(version)s, %(details)s)
ON CONFLICT (source) DO UPDATE SET
    version = excluded.version, details = excluded.details, loaded_at = now()
WHERE (s.version, s.details) IS DISTINCT FROM (excluded.version, excluded.details)
"""
SAVE_ALERT = f"""
INSERT INTO alerts.alerts AS a (source, key, {", ".join(CONTENT)})
VALUES (%(source)s, %(key)s, {", ".join(
    "ST_SetSRID(ST_MakePoint(%(longitude)s, %(latitude)s), 4326)"
    if name == "location"
    else f"%({name})s"
    for name in CONTENT
)})
ON CONFLICT (source, key) DO UPDATE SET
    {", ".join(f"{name} = excluded.{name}" for name in CONTENT)}, outdated = false
WHERE a.outdated OR ROW({", ".join(
    f"a.{name}::bytea" if name == "location" else f"a.{name}" for name in CONTENT
)}) IS DISTINCT FROM ROW({", ".join(
    f"excluded.{name}::bytea" if name == "location" else f"excluded.{name}" for name in CONTENT
)})
"""
# An alert that is no longer found disappears, unless somebody has worked on it.
DELETE_ALERTS = """
DELETE FROM alerts.alerts a
WHERE a.source = %(source)s AND NOT a.key = ANY(%(keys)s)
    AND NOT EXISTS (SELECT FROM alerts.status_changes c WHERE c.alert_id = a.id)
"""
MARK_OUTDATED = """
UPDATE alerts.alerts SET outdated = true
WHERE source = %(source)s AND NOT key = ANY(%(keys)s) AND NOT outdated
"""
FIND_SENSORS = """
SELECT s.external_id, s.freeway, s.direction, ST_X(s.location), ST_Y(s.location)
FROM traffic.sensors s JOIN traffic.data_sources d ON d.id = s.data_source_id
WHERE d.slug = %(slug)s
"""
FIND_SIMULATION = "SELECT version FROM simulation.runs"


def name_place(name: str, others: int, one: str, many: str) -> str:
    if not others:
        return name
    return f"{name} and {others} more {one if others == 1 else many}"


def build_historical(cursor: Cursor, alerts: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Add the names and places of the sensors, which the database holds."""
    cursor.execute(FIND_SENSORS, {"slug": dataset.SLUG})
    sensors = {row[0]: row[1:] for row in cursor.fetchall()}
    needed = {sensor["id"] for alert in alerts for sensor in alert["sensors"]}
    if missing := needed - set(sensors):
        raise AlertsError(
            f"{len(missing)} sensors are not in the database. Run "
            "`python -m data_pipeline load` first"
        )

    def get_name(number: str) -> str:
        freeway, direction = sensors[number][:2]
        return f"Freeway {freeway} {DIRECTIONS.get(direction, direction)}"

    rows = []
    for alert in alerts:
        first = alert["sensors"][0]["id"]
        others = alert["figures"]["places"] - 1
        rows.append(
            {
                **{name: alert.get(name) for name in ("key", *CONTENT)},
                "place": name_place(
                    f"{get_name(first)}, sensor {first}", others, "sensor", "sensors"
                ),
                "longitude": sensors[first][2],
                "latitude": sensors[first][3],
                "places": [
                    {
                        **sensor,
                        "name": f"{get_name(sensor['id'])}, sensor {sensor['id']}",
                        "longitude": sensors[sensor["id"]][2],
                        "latitude": sensors[sensor["id"]][3],
                    }
                    for sensor in alert["sensors"]
                ],
            }
        )
    return rows


def build_simulated(cursor: Cursor, listed: dict[str, Any]) -> list[dict[str, Any]]:
    cursor.execute(FIND_SIMULATION)
    if (listed["simulation_version"],) not in cursor.fetchall():
        raise AlertsError(
            "The simulated alerts belong to other roads than the simulated weekday in the "
            "database. Run `python -m simulation load`, or repeat the days"
        )
    rows = []
    for alert in listed["alerts"]:
        roads = [
            {**road, "id": str(road["id"]), "name": road["name"] or "Unnamed road"}
            for road in alert["roads"]
        ]
        others = alert["figures"]["places"] - 1
        rows.append(
            {
                **{name: alert.get(name) for name in ("key", *CONTENT)},
                "place": name_place(roads[0]["name"], others, "road", "roads"),
                "longitude": alert["location"][0],
                "latitude": alert["location"][1],
                "places": roads,
            }
        )
    return rows


def save(
    cursor: Cursor, source: str, version: str, details: dict[str, Any], rows: list[dict[str, Any]]
) -> dict[str, int]:
    """Bring the alerts of one source in line with the rows. Status and history stay."""
    cursor.execute(
        SAVE_SOURCE, {"source": source, "version": version, "details": json.dumps(details)}
    )
    changed = cursor.rowcount
    keys = [row["key"] for row in rows]
    if len(set(keys)) != len(keys):
        raise AlertsError("Two alerts have the same key")
    cursor.execute(DELETE_ALERTS, {"source": source, "keys": keys})
    changed += cursor.rowcount
    cursor.execute(MARK_OUTDATED, {"source": source, "keys": keys})
    changed += cursor.rowcount
    for row in rows:
        values = {
            name: json.dumps(value) if name in ("places", "figures", "series") else value
            for name, value in row.items()
        }
        cursor.execute(SAVE_ALERT, {**values, "source": source})
        changed += cursor.rowcount
    return {"alerts": len(rows), "changed_rows": changed}


def describe_historical(
    listed: dict[str, Any], choice: dict[str, Any], test: dict[str, Any]
) -> dict[str, Any]:
    chosen = test["methods"][listed["method"]]
    zone = ZoneInfo(dataset.TIMEZONE)
    dates = [datetime.fromisoformat(time).astimezone(zone).date() for time in listed["period"]]
    return {
        "method": listed["method"],
        "limits": listed["limits"],
        "period": listed["period"],
        "local_dates": [day.isoformat() for day in dates],
        "data_version": listed["data_version"],
        "time_zone": dataset.TIMEZONE,
        "data": {
            "name": dataset.TITLE,
            "licence": dataset.LICENCE,
            "licence_url": dataset.LICENCE_URL,
            "source_url": dataset.RECORD_URL,
        },
        "evaluation": {
            "artificial_events": chosen["all"]["events"],
            "share_found": chosen["all"]["share_found"],
            "median_delay_minutes": chosen["all"]["median_delay_minutes"],
            "alerts_per_sensor_day": chosen["alerts_per_sensor_day"],
            "by_size": {name: row["share_found"] for name, row in chosen["size"].items()},
        },
        "methods": {
            name: {
                "share_found": row["all"]["share_found"],
                "alerts_per_sensor_day": row["alerts_per_sensor_day"],
            }
            for name, row in test["methods"].items()
        },
        "chosen_on_validation": choice["selected"],
    }


def describe_simulated(listed: dict[str, Any], results: dict[str, Any]) -> dict[str, Any]:
    return {
        "method": listed["method"],
        "limits": listed["limits"],
        "days": listed["days"],
        "normal_days": listed["normal_days"],
        "simulation_version": listed["simulation_version"],
        "evaluation": {name: results[name] for name in ("found", "missed", "false")},
    }


def load_alerts(paths: AlertPaths, engine: Engine | None = None) -> dict[str, dict[str, int]]:
    """Load both sources in one transaction, so the page never shows a part of them."""
    files = (paths.historical, paths.choice, paths.test, paths.simulated, paths.simulated_results)
    if missing := [path.name for path in files if not path.exists()]:
        raise AlertsError(f"Run the earlier commands first. Missing: {', '.join(missing)}")
    listed, choice, test, simulated, results = map(read_json, files)
    # A new choice or evaluation without a new list would describe other alerts.
    if (
        listed["limits"] != choice["methods"][choice["selected"]]["limits"]
        or listed["limits"] != test["limits"]
        or simulated["version"] != results["version"]
    ):
        raise AlertsError("The files belong to different settings. Repeat the commands in order")
    with open_transaction(engine) as cursor:
        cursor.execute("SET LOCAL TIME ZONE 'UTC'")
        return {
            HISTORICAL: save(
                cursor,
                HISTORICAL,
                listed["version"],
                describe_historical(listed, choice, test),
                build_historical(cursor, listed["alerts"]),
            ),
            SIMULATED: save(
                cursor,
                SIMULATED,
                simulated["version"],
                describe_simulated(simulated, results),
                build_simulated(cursor, simulated),
            ),
        }
