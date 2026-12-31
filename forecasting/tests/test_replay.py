from collections.abc import Iterator
from dataclasses import replace
from uuid import uuid4

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError

from data_pipeline import dataset
from data_pipeline.config import DatabaseSettings
from data_pipeline.storage.postgres import create_database_engine, open_transaction
from forecasting import replay
from forecasting.config import HORIZONS_MINUTES
from forecasting.errors import ForecastingError
from forecasting.registry import Forecaster
from forecasting.replay import Replay
from forecasting.stages import STAGES, Workflow

GAP_SENSOR = 1


@pytest.fixture(scope="module")
def gapped(panel):
    """The last three days, with a long gap and copied readings at one sensor."""
    speed = panel.speed.copy()
    end = len(speed)
    speed[end - 400 : end - 300, GAP_SENSOR] = np.nan
    duplicated = panel.duplicated.copy()
    duplicated[end - 200 : end - 100, 2] = True
    # Unusable readings are empty in a panel, whatever the reason.
    speed[duplicated] = np.nan
    return replace(
        panel,
        speed=speed,
        duplicated=duplicated,
        periods={**panel.periods, "test": (end - 3 * 288, end)},
    )


@pytest.fixture(scope="module")
def workflow(panel, settings, tmp_path_factory) -> Workflow:
    workflow = Workflow(settings, tmp_path_factory.mktemp("replay"), lambda: panel)
    for stage in STAGES:
        if stage != "report":
            getattr(workflow, stage)()
    return workflow


@pytest.fixture(scope="module")
def past(gapped, workflow) -> Replay:
    return Replay(gapped, Forecaster(workflow.paths.package))


@pytest.fixture
def engine(panel) -> Iterator[Engine]:
    """A temporary database that holds the sensors, separate from the real one."""
    settings = DatabaseSettings()
    name = f"cityflow_test_{uuid4().hex}"
    server = create_database_engine(settings).execution_options(isolation_level="AUTOCOMMIT")
    try:
        with server.connect() as connection:
            connection.execute(text(f"CREATE DATABASE {name}"))
    except OperationalError:
        pytest.skip("PostgreSQL is not running")
    engine = create_database_engine(settings.model_copy(update={"postgres_db": name}))
    with open_transaction(engine) as cursor:
        cursor.execute(
            "INSERT INTO traffic.data_sources (slug, title, label, region, url, doi, licence, "
            "licence_url, files, time_zone, first_reading_at, last_reading_at) VALUES "
            "(%s, '', 'historical', '', '', '', '', '', '[]', %s, now(), now()) RETURNING id",
            (dataset.SLUG, dataset.TIMEZONE),
        )
        source = cursor.fetchone()[0]
        for sensor in panel.network.sensor_ids:
            cursor.execute(
                "INSERT INTO traffic.sensors (data_source_id, external_id, freeway, direction, "
                "lane_type, lanes, location) VALUES (%s, %s, 101, 'N', 'ML', 4, "
                "ST_SetSRID(ST_MakePoint(-121.9, 37.3), 4326))",
                (source, sensor),
            )
    yield engine
    engine.dispose()
    with server.connect() as connection:
        connection.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
    server.dispose()


def read(engine: Engine, query: str) -> list[tuple]:
    with engine.connect() as connection:
        return [tuple(row) for row in connection.execute(text(query))]


def list_forecasts(past: Replay) -> pd.DataFrame:
    sensors = np.arange(len(past.panel.network.sensor_ids), dtype=np.int32)
    return pd.concat(part.to_pandas() for part in past.build_forecasts(sensors))


def test_issue_times_stay_inside_the_test_period(past):
    start, end = past.panel.periods["test"]
    assert past.rows[0] - 11 >= start
    assert past.rows[-1] + 24 < end
    assert set(past.panel.index[past.rows].minute) == {0, 30}
    assert past.estimate()[0] >= len(list_forecasts(past))


def test_forecasts_equal_those_from_data_known_at_the_time(past):
    """The replay must not differ from a forecast that has no access to later readings."""
    stored = list_forecasts(past).set_index(["issued_at", "horizon_minutes", "sensor_id"])
    panel = past.panel
    ids = panel.network.sensor_ids
    for row in past.rows[[0, 40, -1]]:
        known = slice(row + 1 - 9 * 288, row + 1)
        history = pd.DataFrame(panel.speed[known], index=panel.index[known], columns=ids)
        expected = past.forecaster.forecast(history)
        for item in expected.itertuples():
            key = (
                item.forecast_time.tz_localize(None),
                item.horizon_minutes,
                ids.index(item.sensor_id),
            )
            found = stored.loc[key]
            for name in ("speed_kmh", "lower_kmh", "upper_kmh"):
                assert found[name] == pytest.approx(getattr(item, name), abs=1e-4)


def test_unusable_readings_are_never_stored_as_observed(past):
    forecasts = list_forecasts(past)
    rows = past.panel.index.tz_localize(None).get_indexer(forecasts["target_at"])
    actual = past.panel.speed[rows, forecasts["sensor_id"]]
    copied = past.panel.duplicated[rows, forecasts["sensor_id"]]

    np.testing.assert_array_equal(forecasts["observed_kmh"].to_numpy(np.float32), actual)
    assert copied.any() and forecasts.loc[copied, "observed_kmh"].isna().all()
    assert not forecasts.loc[forecasts["observed_kmh"].isna(), "evaluated"].any()


def test_default_time_is_a_weekday_evening(past):
    local = past.choose_default().tz_convert(dataset.TIMEZONE)
    assert (local.hour, local.minute) == (17, 0)
    assert local.day_of_week < 5


def test_repeated_load_creates_no_duplicates(gapped, workflow, engine):
    first = replay.run(gapped, workflow.paths, engine=engine)
    query = "SELECT * FROM traffic.speed_forecasts ORDER BY 1, 4, 9"
    state = read(engine, query)
    second = replay.run(gapped, workflow.paths, engine=engine)

    assert first["speed_forecasts"]["changed"] == first["speed_forecasts"]["rows"] == len(state)
    for name in ("forecast_sensors", "observed_speeds", "speed_forecasts"):
        assert second[name] == {"rows": first[name]["rows"], "changed": 0}
    assert read(engine, query) == state
    assert read(engine, "SELECT count(*) FROM traffic.forecast_runs") == [(1,)]
    assert {row["horizon_minutes"] for row in first["accuracy"]} == set(HORIZONS_MINUTES)

    # A changed and an obsolete row are repaired, and the others stay.
    with engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE traffic.speed_forecasts SET observed_kmh = 1 WHERE ctid = "
                "(SELECT min(ctid) FROM traffic.speed_forecasts)"
            )
        )
        connection.execute(
            text(
                "INSERT INTO traffic.speed_forecasts SELECT issued_at - interval '1 year', "
                "target_at - interval '1 year', run_id, sensor_id, speed_kmh, lower_kmh, "
                "upper_kmh, observed_kmh, horizon_minutes, evaluated "
                "FROM traffic.speed_forecasts LIMIT 1"
            )
        )
    assert replay.run(gapped, workflow.paths, engine=engine)["speed_forecasts"]["changed"] == 2
    assert read(engine, query) == state


def test_stored_errors_follow_from_the_stored_rows(gapped, workflow, past, engine):
    result = replay.run(gapped, workflow.paths, engine=engine)
    forecasts = list_forecasts(past)
    chosen = forecasts[forecasts["evaluated"]]
    error = (chosen["speed_kmh"] - chosen["observed_kmh"]).abs()
    expected = error.groupby(chosen["horizon_minutes"]).mean()
    for row in result["accuracy"]:
        assert row["mae"] == pytest.approx(expected[row["horizon_minutes"]], abs=1e-4)


def test_estimate_does_not_touch_the_database(gapped, workflow, monkeypatch):
    monkeypatch.setattr(replay, "open_transaction", lambda *_: pytest.fail("database used"))
    assert replay.run(gapped, workflow.paths, estimate_only=True)["forecasts"] > 0


def test_other_data_version_is_refused(gapped, workflow):
    with pytest.raises(ForecastingError, match="data version"):
        Replay(replace(gapped, version="other"), Forecaster(workflow.paths.package))


def test_missing_traffic_data_is_explained(gapped, workflow, engine):
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM traffic.data_sources"))
    with pytest.raises(ForecastingError, match="data_pipeline load"):
        replay.run(gapped, workflow.paths, engine=engine)
