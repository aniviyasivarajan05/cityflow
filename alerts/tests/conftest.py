from collections.abc import Iterator
from dataclasses import replace
from uuid import uuid4

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError

from alerts.config import AlertPaths, Settings
from alerts.historical import Grid, Historical
from data_pipeline.config import DatabaseSettings
from data_pipeline.dataset import KMH_PER_MPH
from data_pipeline.storage.postgres import create_database_engine
from forecasting.datasets import Network, Panel, build_calendar

SENSORS = 6
DAYS = 91
DAY = 288


@pytest.fixture(scope="session")
def history() -> tuple[Panel, np.ndarray]:
    """Thirteen weeks at six sensors in a row, with a rush hour in the evening.

    The last sensor is a copy on some days of the test period.
    """
    rng = np.random.default_rng(1)
    index = pd.date_range("2017-01-01 08:00", periods=DAYS * DAY, freq="5min", tz="UTC")
    calendar = build_calendar(index)
    hour, weekday = calendar.hour[: len(index)], calendar.weekday[: len(index)]
    rush = 60 * np.exp(-(((hour - 17) / 1.2) ** 2)) * (weekday < 5)
    speed = np.stack([105 + sensor - rush for sensor in range(SENSORS)], 1)
    speed = speed + rng.normal(0, 2, speed.shape)
    source = np.round(speed / KMH_PER_MPH, 1).astype(np.float32)
    # A sensor that keeps its value for four hours by day, and one without data for an hour
    stuck, lost = 80 * DAY + 60, 82 * DAY + 60
    source[stuck : stuck + 48, 0] = source[stuck, 0]
    source[lost : lost + 12, 1] = 0
    duplicated = np.zeros(source.shape, dtype=bool)
    duplicated[85 * DAY : 86 * DAY, 5] = True
    usable = np.where((source == 0) | duplicated, np.nan, source) * KMH_PER_MPH
    before, after = np.arange(-1, SENSORS - 1), np.append(np.arange(1, SENSORS), -1)
    gap = np.full(SENSORS, -1)
    panel = Panel(
        index=index,
        speed=usable.astype(np.float32),
        duplicated=duplicated,
        network=Network(
            sensor_ids=[str(1001 + number) for number in range(SENSORS)],
            lanes=np.full(SENSORS, 4, dtype=np.float32),
            upstream=np.stack([before, gap, gap], 1).astype(np.int32),
            downstream=np.stack([after, gap, gap], 1).astype(np.int32),
        ),
        calendar=calendar,
        periods={
            "train": (0, 63 * DAY),
            "validation": (63 * DAY, 77 * DAY),
            "test": (77 * DAY, DAYS * DAY),
        },
        version="synthetic",
    )
    return panel, source


@pytest.fixture(scope="session")
def settings() -> Settings:
    return Settings(forest_trees=20, forest_readings=6_000, forest_sample=256, faults_each=4)


@pytest.fixture(scope="session")
def grid() -> Grid:
    return Grid(
        deviation=(4, 6),
        fall=(0.2,),
        usual_congestion=(0.02,),
        readings=(2,),
        forest_scores=(0.5, 0.9),
        needed_scores=(0.2,),
        alone_scores=(0.98,),
    )


@pytest.fixture(scope="session")
def historical(history, settings, grid, tmp_path_factory) -> Historical:
    """A finished choice, test and replay."""
    paths = AlertPaths(tmp_path_factory.mktemp("alerts"))
    historical = Historical(lambda: history, settings, paths, grid, workers=1)
    historical.choose()
    historical.test()
    historical.replay()
    return historical


@pytest.fixture
def fresh(history, settings, grid, tmp_path) -> Historical:
    return Historical(lambda: history, settings, AlertPaths(tmp_path), grid, workers=1)


@pytest.fixture
def change_readings(history):
    """Return the history with other values of the source."""
    panel, source = history

    def change(edit) -> tuple[Panel, np.ndarray]:
        changed = source.copy()
        edit(changed)
        usable = np.where((changed == 0) | panel.duplicated, np.nan, changed) * KMH_PER_MPH
        return replace(panel, speed=usable.astype(np.float32)), changed

    return change


@pytest.fixture
def engine() -> Iterator[Engine]:
    """A temporary database, so that the tests never touch the real one."""
    settings = DatabaseSettings()
    name = f"cityflow_test_{uuid4().hex}"
    server = create_database_engine(settings).execution_options(isolation_level="AUTOCOMMIT")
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
