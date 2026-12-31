import json
from pathlib import Path

import pytest
from sqlalchemy import Engine, text

from alerts.config import AlertPaths
from alerts.errors import AlertsError
from alerts.storage import load_alerts
from data_pipeline import dataset
from data_pipeline.storage.postgres import open_transaction
from forecasting.state import read_json, write_json

SERIES = {"minutes": [600], "actual_kmh": [12.0], "normal_kmh": [30.0], "normal_low_kmh": [25.0]}


def make_simulated(start: int = 600) -> dict:
    return {
        "key": f"sudden_drop:201:7001:{start}",
        "kind": "sudden_drop",
        "severity": "medium",
        "level": "severe",
        "simulated_day": 201,
        "start_minute": start,
        "detected_minute": start + 15,
        "end_minute": start + 30,
        "roads": [{"id": 7001, "name": "", "start_minute": start, "end_minute": start + 30}],
        "location": [76.2, 10.5],
        "reason": "The speed fell.",
        "figures": {"places": 1, "duration_minutes": 30},
        "series": SERIES,
    }


@pytest.fixture
def paths(historical, tmp_path: Path) -> AlertPaths:
    """The alerts of the synthetic readings and two simulated ones."""
    paths = AlertPaths(tmp_path)
    for name in ("historical", "choice", "test"):
        write_json(getattr(paths, name), read_json(getattr(historical.paths, name)))
    write_json(
        paths.simulated,
        {
            "version": "a",
            "simulation_version": "roads",
            "method": "rules",
            "limits": {},
            "normal_days": 10,
            "days": [201],
            "alerts": [make_simulated(), make_simulated(700)],
        },
    )
    write_json(paths.simulated_results, {"version": "a", "found": 1, "missed": 0, "false": 1})
    return paths


@pytest.fixture
def database(engine: Engine) -> Engine:
    with open_transaction(engine) as cursor:
        cursor.execute(
            "INSERT INTO traffic.data_sources (slug, title, label, region, url, doi, licence, "
            "licence_url, files, time_zone, first_reading_at, last_reading_at) VALUES "
            "(%s, '', 'historical', '', '', '', '', '', '[]', %s, now(), now()) RETURNING id",
            (dataset.SLUG, dataset.TIMEZONE),
        )
        source = cursor.fetchone()[0]
        for number in range(6):
            cursor.execute(
                "INSERT INTO traffic.sensors (data_source_id, external_id, freeway, direction, "
                "lane_type, lanes, location) VALUES (%s, %s, 101, 'N', 'ML', 4, "
                "ST_SetSRID(ST_MakePoint(-121.9, 37.3), 4326))",
                (source, str(1001 + number)),
            )
        cursor.execute(
            "INSERT INTO network.networks (city, centre, radius_km, source, data_date, "
            "downloaded_at, sha256, results) VALUES ('Testville', "
            "ST_SetSRID(ST_MakePoint(76, 10), 4326), 1, '{}', now(), now(), 'x', '{}') "
            "RETURNING id"
        )
        cursor.execute(
            "INSERT INTO simulation.runs (network_id, network_sha256, version, program, "
            "start_minute, end_minute, interval_minutes, few_vehicles, assumptions, results) "
            "VALUES (%s, 'x', 'roads', '', 360, 1320, 15, 5, '[]', '{}')",
            (cursor.fetchone()[0],),
        )
    return engine


def read(engine: Engine, query: str) -> list:
    with engine.begin() as connection:
        return list(connection.execute(text(query)))


def test_a_second_load_changes_nothing(paths: AlertPaths, database: Engine) -> None:
    first = load_alerts(paths, database)
    expected = len(read_json(paths.historical)["alerts"])
    assert first["historical_replay"]["alerts"] == expected
    before = read(database, "SELECT * FROM alerts.alerts ORDER BY id")
    second = load_alerts(paths, database)
    assert [counts["changed_rows"] for counts in second.values()] == [0, 0]
    assert read(database, "SELECT * FROM alerts.alerts ORDER BY id") == before
    assert len(before) == expected + 2


def test_every_alert_keeps_its_source_and_kind_of_time(
    paths: AlertPaths, database: Engine
) -> None:
    load_alerts(paths, database)
    rows = read(
        database,
        "SELECT source, bool_and(started_at IS NOT NULL), bool_and(simulated_day IS NOT NULL) "
        "FROM alerts.alerts GROUP BY source ORDER BY source",
    )
    assert [tuple(row) for row in rows] == [
        ("historical_replay", True, False),
        ("simulated", False, True),
    ]
    places = {row[0] for row in read(database, "SELECT place FROM alerts.alerts")}
    assert "Unnamed road" in places
    assert "Freeway 101 north, sensor 1002" in places


def test_a_load_keeps_the_status_and_reviewed_alerts(paths: AlertPaths, database: Engine) -> None:
    load_alerts(paths, database)
    read(
        database,
        "WITH c AS (UPDATE alerts.alerts SET status = 'confirmed', status_changed_at = now() "
        "WHERE start_minute = 600 RETURNING id) INSERT INTO alerts.status_changes "
        "(alert_id, from_status, to_status, note) SELECT id, 'new', 'confirmed', 'Seen' FROM c "
        "RETURNING id",
    )
    query = "SELECT start_minute, status, outdated FROM alerts.alerts WHERE source = 'simulated'"
    load_alerts(paths, database)
    assert sorted(map(tuple, read(database, query))) == [
        (600, "confirmed", False),
        (700, "new", False),
    ]
    # Neither alert is found any more. Only the one with a history stays, marked as outdated.
    listed = read_json(paths.simulated)
    write_json(paths.simulated, listed | {"alerts": [make_simulated(800)]})
    load_alerts(paths, database)
    assert sorted(map(tuple, read(database, query))) == [
        (600, "confirmed", True),
        (800, "new", False),
    ]
    write_json(paths.simulated, listed)
    load_alerts(paths, database)
    assert sorted(map(tuple, read(database, query)))[0] == (600, "confirmed", False)


def test_alerts_of_other_roads_or_settings_are_refused(
    paths: AlertPaths, database: Engine
) -> None:
    listed = read_json(paths.simulated)
    write_json(paths.simulated, listed | {"simulation_version": "earlier"})
    with pytest.raises(AlertsError, match="other roads"):
        load_alerts(paths, database)
    assert read(database, "SELECT count(*) FROM alerts.alerts")[0][0] == 0
    write_json(paths.simulated, listed | {"version": "b"})
    with pytest.raises(AlertsError, match="different settings"):
        load_alerts(paths, database)
    paths.simulated.unlink()
    with pytest.raises(AlertsError, match="Missing"):
        load_alerts(paths, database)


def test_the_database_refuses_mixed_or_incomplete_times(
    paths: AlertPaths, database: Engine
) -> None:
    load_alerts(paths, database)
    for change in (
        "simulated_day = 1",
        "started_at = NULL",
        "ended_at = started_at",
        "source = 'simulated'",
        "status = 'unknown'",
    ):
        with pytest.raises(Exception, match="violates"):
            read(
                database,
                f"UPDATE alerts.alerts SET {change} WHERE source = 'historical_replay' "
                "RETURNING id",
            )


def test_artificial_events_are_never_stored(paths: AlertPaths, database: Engine) -> None:
    load_alerts(paths, database)
    count = read(
        database, "SELECT count(*) FROM alerts.alerts WHERE source = 'historical_replay'"
    )[0][0]
    # The test period has two faults and no artificial event.
    listed = read_json(paths.historical)["alerts"]
    assert count == len(listed)
    assert count < read_json(paths.test)["events"]
    assert "artificial" not in json.dumps(listed)
