from collections.abc import Iterator
from uuid import uuid4

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError

from data_pipeline import dataset
from data_pipeline.config import DatabaseSettings
from data_pipeline.storage.postgres import create_database_engine, open_transaction
from forecasting.config import Settings
from forecasting.datasets import Network, Panel, build_calendar
from forecasting.stages import STAGES, Workflow

SENSORS = 4
DAYS = 91


@pytest.fixture(scope="session")
def panel() -> Panel:
    """Thirteen weeks at four sensors in a row, with a rush hour of varying strength."""
    rng = np.random.default_rng(1)
    index = pd.date_range("2017-01-01 08:00", periods=DAYS * 288, freq="5min", tz="UTC")
    calendar = build_calendar(index)
    hour = calendar.hour[: len(index)]
    weekday = calendar.weekday[: len(index)]
    strength = rng.uniform(20, 60, DAYS + 1)[np.arange(len(index)) // 288]
    rush = np.exp(-(((hour - 17) / 1.5) ** 2)) * (weekday < 5) * strength
    speed = np.stack([105 + sensor - np.roll(rush, 3 * sensor) for sensor in range(SENSORS)], 1)
    speed = (speed + rng.normal(0, 1.5, speed.shape)).astype(np.float32)
    speed[rng.random(speed.shape) < 0.002] = np.nan
    before, after = np.arange(-1, SENSORS - 1), np.append(np.arange(1, SENSORS), -1)
    gap = np.full(SENSORS, -1)
    return Panel(
        index=index,
        speed=speed,
        duplicated=np.zeros(speed.shape, dtype=bool),
        network=Network(
            sensor_ids=[str(1001 + number) for number in range(SENSORS)],
            lanes=np.full(SENSORS, 4, dtype=np.float32),
            upstream=np.stack([before, gap, gap], 1).astype(np.int32),
            downstream=np.stack([after, gap, gap], 1).astype(np.int32),
        ),
        calendar=calendar,
        periods={
            "train": (0, 63 * 288),
            "validation": (63 * 288, 77 * 288),
            "test": (77 * 288, DAYS * 288),
        },
        version="synthetic",
    )


@pytest.fixture(scope="session")
def settings() -> Settings:
    return Settings(
        threads=2,
        warm_up_days=21,
        training_windows=8_000,
        forest_windows=2_000,
        tuning_windows=3_000,
        tuning_validation_windows=2_000,
        folds=2,
        fold_days=7,
        trials=2,
        longest_boosting=40,
        patience=10,
        explained_windows=200,
        chunk_windows=1_500,
    )


@pytest.fixture(scope="session")
def workflow(panel, settings, tmp_path_factory) -> Workflow:
    """A complete run on synthetic data, shared because it takes most of the time."""
    root = tmp_path_factory.mktemp("forecasting")
    workflow = Workflow(settings, root, lambda: panel)
    for stage in STAGES:
        getattr(workflow, stage)()
    return workflow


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
