import json
from collections.abc import Callable, Iterator
from dataclasses import asdict, replace
from uuid import uuid4

import pandas as pd
import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError

from data_pipeline.analysis import analyse
from data_pipeline.cleaning import clean, get_local_hours, split
from data_pipeline.config import DatabaseSettings, Paths, Rules
from data_pipeline.dataset import KMH_PER_MPH
from data_pipeline.flat_review import review_flat_readings
from data_pipeline.reporting import write_report
from data_pipeline.sources import RawData
from data_pipeline.shared_days import compare_shared_days, summarise_shared_days
from data_pipeline.storage.parquet import read_readings, write_analysis, write_dataset
from data_pipeline.storage.postgres import create_database_engine, load
from data_pipeline.validation import validate, write_findings

MakeSpeeds = Callable[[str, int], pd.DataFrame]
MakeRaw = Callable[[pd.DataFrame], RawData]


@pytest.fixture
def raw(make_speeds: MakeSpeeds, make_raw: MakeRaw) -> RawData:
    """Two days around a month boundary, with one short and one long gap."""
    speeds = make_speeds("2017-01-31", 576)
    speeds.iloc[13, 0] = 0
    speeds.iloc[24:36, 1] = float("nan")
    return make_raw(speeds)


def store(raw: RawData, paths: Paths) -> int:
    rules = Rules()
    data = clean(raw.speeds, rules)
    shared_days = compare_shared_days(raw, data.copied_days)
    review = {
        "rules": asdict(rules),
        "flat_readings": review_flat_readings(
            data.source, get_local_hours(data.index), raw.connection_weights, rules
        ),
        "shared_days": summarise_shared_days(shared_days, data.copied_days),
    }
    rows = write_dataset(raw, data, split(data.index), review, shared_days, paths)
    # Two days hold enough readings when a single night is required.
    analysis = analyse(read_readings(paths), replace(rules, free_flow_min_nights=1))
    write_analysis(analysis, paths)
    return rows


@pytest.fixture
def engine() -> Iterator[Engine]:
    """A temporary database, so that the tests never touch the real one."""
    settings = DatabaseSettings()
    name = f"cityflow_test_{uuid4().hex}"
    server = create_database_engine(settings).execution_options(
        isolation_level="AUTOCOMMIT"
    )
    try:
        with server.connect() as connection:
            connection.execute(text(f"CREATE DATABASE {name}"))
    except OperationalError:
        pytest.skip("PostgreSQL is not running")
    engine = create_database_engine(settings.model_copy(update={"postgres_db": name}))
    yield engine
    engine.dispose()
    with server.connect() as connection:
        connection.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
    server.dispose()


def test_readings_are_partitioned_and_repeatable(raw: RawData, paths: Paths) -> None:
    assert store(raw, paths) == 3 * 576
    first = {p.name: pd.read_parquet(p) for p in paths.readings.iterdir()}
    assert store(raw, paths) == 3 * 576
    second = {p.name: pd.read_parquet(p) for p in paths.readings.iterdir()}

    assert list(first) == ["month=2017-01", "month=2017-02"]
    for name, frame in first.items():
        pd.testing.assert_frame_equal(frame, second[name])
    frame = first["month=2017-01"]
    assert str(frame["time_utc"].dt.tz) == "UTC"
    assert frame["time_utc"].min() == pd.Timestamp("2017-01-31 08:00", tz="UTC")
    known = frame.dropna(subset="speed_mph")
    pd.testing.assert_series_equal(
        known["speed_kmh"],
        (known["speed_mph"] * KMH_PER_MPH).round(2),
        check_names=False,
    )


def read_state(engine: Engine) -> list[list[tuple]]:
    queries = (
        "SELECT * FROM traffic.sensors ORDER BY id",
        "SELECT * FROM traffic.sensor_connections ORDER BY 1, 2",
        "SELECT * FROM traffic.hourly_speeds ORDER BY 1, 2",
        "SELECT * FROM traffic.daily_sensor_speeds ORDER BY 1, 2",
        "SELECT * FROM traffic.network_hours ORDER BY 1, 2",
        "SELECT * FROM traffic.daily_speed_bins ORDER BY 1, 2, 3",
        "SELECT * FROM traffic.analysis_results ORDER BY 1, 2",
    )
    with engine.connect() as connection:
        return [[tuple(row) for row in connection.execute(text(q))] for q in queries]


def test_repeated_load_changes_nothing(
    raw: RawData, paths: Paths, engine: Engine
) -> None:
    store(raw, paths)

    first = load(paths, engine)
    state = read_state(engine)
    second = load(paths, engine)

    assert {name: first[name] for name in list(first)[:6]} == {
        "data_sources": 1,
        "sensors": 3,
        "sensor_connections": 3,
        "hourly_speeds": 3 * 48,
        "daily_sensor_speeds": 3 * 2,
        "network_hours": 48,
    }
    assert first["changed_rows"] == sum(first.values()) - 1 - first["changed_rows"]
    assert second == first | {"changed_rows": 0}
    assert read_state(engine) == state


def test_load_follows_changes_in_the_files(
    raw: RawData, paths: Paths, engine: Engine
) -> None:
    store(raw, paths)
    load(paths, engine)

    raw.speeds.iloc[0, 0] += 1
    shorter = RawData(
        raw.speeds.iloc[:564],
        raw.sensors,
        raw.connection_ids,
        raw.connection_weights,
    )
    store(shorter, paths)
    result = load(paths, engine)

    assert result["hourly_speeds"] == 3 * 47
    with engine.connect() as connection:
        latest = connection.execute(
            text("SELECT max(hour_start), count(*) FROM traffic.network_hours")
        ).one()
    assert tuple(latest) == (pd.Timestamp("2017-02-02 06:00", tz="UTC"), 47)


def test_duplicated_readings_are_counted_per_hour(
    raw: RawData, paths: Paths, engine: Engine
) -> None:
    raw.speeds.iloc[288:, 2] = raw.speeds.iloc[:288, 2].to_numpy()
    store(raw, paths)
    load(paths, engine)

    with engine.connect() as connection:
        hours = connection.execute(
            text(
                "SELECT external_id, count(*), min(hour_start) "
                "FROM traffic.hourly_speeds JOIN traffic.sensors s ON s.id = sensor_id "
                "WHERE duplicated_readings = 12 GROUP BY external_id"
            )
        ).all()

    start = pd.Timestamp("2017-02-01 08:00", tz="UTC")
    assert [tuple(row) for row in hours] == [("1003", 24, start)]


def test_report_lists_copied_days(raw: RawData, paths: Paths) -> None:
    raw.speeds.iloc[288:, 2] = raw.speeds.iloc[:288, 2].to_numpy()
    write_findings(validate(raw, Rules()), paths.validation)
    store(raw, paths)

    write_report(paths)

    report = json.loads(paths.report_json.read_text())
    assert report["copied_days"]["pairs"] == [
        {
            "copied_day": "2017-02-01",
            "source_day": "2017-01-31",
            "split": "train and validation and test",
            "source_split": "train",
            "sensors": ["1003"],
            "lowest_match_percent": 100.0,
        }
    ]
    periods = report["splits"].values()
    assert sum(period["usability"]["duplicated"] for period in periods) == 288
    assert report["splits"]["test"]["usability"]["sensors_without_usable_windows"] == 1
    assert "| 2017-02-01 | 2017-01-31 | 1 | 100.0% |" in paths.report_markdown.read_text()


def test_stored_values(raw: RawData, paths: Paths, engine: Engine) -> None:
    store(raw, paths)
    load(paths, engine)

    with engine.connect() as connection:
        source = connection.execute(
            text("SELECT * FROM traffic.data_sources")
        ).one()
        location = connection.execute(
            text(
                "SELECT name, ST_X(location), ST_Y(location), ST_SRID(location) "
                "FROM traffic.sensors WHERE external_id = '1003'"
            )
        ).one()
        hours = connection.execute(
            text(
                "SELECT external_id, mean_speed_mph, observed_readings, "
                "filled_readings, missing_readings, analysed_readings FROM traffic.hourly_speeds "
                "JOIN traffic.sensors s ON s.id = sensor_id WHERE hour_start IN "
                "('2017-01-31 09:00+00', '2017-01-31 10:00+00') ORDER BY 1, hour_start"
            )
        ).all()

    assert (source.label, source.licence) == ("historical", "CC BY 4.0")
    assert len(source.files) == 3
    assert source.first_reading_at == pd.Timestamp("2017-01-31 08:00", tz="UTC")
    assert tuple(location) == ("First, north", -121.9, 37.1, 4326)
    assert hours[0][2:] == (11, 1, 0, 11)
    assert hours[3][1:] == (None, 0, 0, 12, 0)
    # The filled reading of the first hour does not contribute to its mean.
    observed = raw.speeds.iloc[12:24, 0].drop(raw.speeds.index[13])
    assert hours[0][1] == round(observed.mean(), 2)


def test_report_matches_the_stored_readings(raw: RawData, paths: Paths) -> None:
    write_findings(validate(raw, Rules()), paths.validation)
    store(raw, paths)

    write_report(paths)

    report = json.loads(paths.report_json.read_text())
    assert report["quality"] == {
        "observed": 1715,
        "filled": 1,
        "missing": 12,
        "total": 1728,
        "coverage_percent": 99.306,
    }
    assert report["issues"]["zero"] == {"filled": 1, "missing": 0}
    assert report["issues"]["missing"] == {"filled": 0, "missing": 12}
    assert report["sensors_with_most_missing"] == [
        {"sensor_id": "1002", "missing_percent": 2.08}
    ]
    assert sum(band["readings"] for band in report["speeds"]["bands"]) == 1716
    assert "99.306%" in paths.report_markdown.read_text()
