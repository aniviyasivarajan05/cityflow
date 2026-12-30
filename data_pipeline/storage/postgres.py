import io
import json
from dataclasses import asdict
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.csv
from alembic import command
from alembic.config import Config
from psycopg import Cursor, sql
from sqlalchemy import URL, Connection, Engine, create_engine
from sqlalchemy.exc import OperationalError

from data_pipeline import dataset
from data_pipeline.config import DatabaseSettings, Paths
from data_pipeline.errors import PipelineError
from data_pipeline.storage.parquet import aggregate_hours, list_partitions

ALEMBIC_FILE = Path(__file__).resolve().parents[1] / "alembic.ini"

SAVE_SOURCE = """
INSERT INTO traffic.data_sources (
    slug, title, label, region, url, doi, licence, licence_url, files, time_zone,
    first_reading_at, last_reading_at
) VALUES (
    %(slug)s, %(title)s, %(label)s, %(region)s, %(url)s, %(doi)s, %(licence)s,
    %(licence_url)s, %(files)s, %(time_zone)s, %(first)s, %(last)s
)
ON CONFLICT (slug) DO UPDATE SET
    title = excluded.title, label = excluded.label, region = excluded.region,
    url = excluded.url, doi = excluded.doi, licence = excluded.licence,
    licence_url = excluded.licence_url, files = excluded.files,
    time_zone = excluded.time_zone, first_reading_at = excluded.first_reading_at,
    last_reading_at = excluded.last_reading_at, loaded_at = now()
RETURNING id
"""

# Each statement pair below first removes rows that are no longer in the dataset,
# then adds or updates the others. Rows that have not changed are left alone.
DELETE_SENSORS = """
DELETE FROM traffic.sensors s WHERE data_source_id = %(source)s
AND NOT EXISTS (SELECT FROM new_sensors n WHERE n.sensor_id = s.external_id)
"""
SAVE_SENSORS = """
INSERT INTO traffic.sensors AS s (
    data_source_id, external_id, name, freeway, direction, lane_type, lanes,
    length_miles, absolute_postmile, location
)
SELECT %(source)s, sensor_id, name, freeway, direction, lane_type, lanes,
    length_miles, absolute_postmile, ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)
FROM new_sensors
ON CONFLICT (data_source_id, external_id) DO UPDATE SET
    name = excluded.name, freeway = excluded.freeway, direction = excluded.direction,
    lane_type = excluded.lane_type, lanes = excluded.lanes,
    length_miles = excluded.length_miles,
    absolute_postmile = excluded.absolute_postmile, location = excluded.location
WHERE (s.name, s.freeway, s.direction, s.lane_type, s.lanes, s.length_miles,
    s.absolute_postmile, s.location::bytea)
IS DISTINCT FROM (excluded.name, excluded.freeway, excluded.direction,
    excluded.lane_type, excluded.lanes, excluded.length_miles,
    excluded.absolute_postmile, excluded.location::bytea)
"""
NEW_CONNECTIONS = """
CREATE TEMP TABLE keyed_connections ON COMMIT DROP AS
SELECT f.id AS from_id, t.id AS to_id, n.weight
FROM new_connections n
JOIN traffic.sensors f ON f.external_id = n.from_sensor_id
    AND f.data_source_id = %(source)s
JOIN traffic.sensors t ON t.external_id = n.to_sensor_id
    AND t.data_source_id = %(source)s
"""
DELETE_CONNECTIONS = """
DELETE FROM traffic.sensor_connections c USING traffic.sensors s
WHERE s.id = c.from_sensor_id AND s.data_source_id = %(source)s
AND NOT EXISTS (
    SELECT FROM keyed_connections k
    WHERE k.from_id = c.from_sensor_id AND k.to_id = c.to_sensor_id
)
"""
SAVE_CONNECTIONS = """
INSERT INTO traffic.sensor_connections AS c (from_sensor_id, to_sensor_id, weight)
SELECT from_id, to_id, weight FROM keyed_connections
ON CONFLICT (from_sensor_id, to_sensor_id) DO UPDATE SET weight = excluded.weight
WHERE c.weight IS DISTINCT FROM excluded.weight
"""
NEW_HOURS = """
CREATE TEMP TABLE keyed_hours ON COMMIT DROP AS
SELECT s.id, n.hour_start, n.mean_speed_mph, n.mean_speed_kmh, n.min_speed_mph,
    n.max_speed_mph, n.observed_readings, n.filled_readings, n.missing_readings,
    n.duplicated_readings
FROM new_hours n
JOIN traffic.sensors s ON s.external_id = n.sensor_id AND s.data_source_id = %(source)s
"""
DELETE_HOURS = """
DELETE FROM traffic.hourly_speeds h USING traffic.sensors s
WHERE s.id = h.sensor_id AND s.data_source_id = %(source)s
AND NOT EXISTS (
    SELECT FROM keyed_hours k WHERE k.id = h.sensor_id AND k.hour_start = h.hour_start
)
"""
SAVE_HOURS = """
INSERT INTO traffic.hourly_speeds AS h (
    sensor_id, hour_start, mean_speed_mph, mean_speed_kmh, min_speed_mph,
    max_speed_mph, observed_readings, filled_readings, missing_readings,
    duplicated_readings
)
SELECT * FROM keyed_hours
ON CONFLICT (sensor_id, hour_start) DO UPDATE SET
    mean_speed_mph = excluded.mean_speed_mph, mean_speed_kmh = excluded.mean_speed_kmh,
    min_speed_mph = excluded.min_speed_mph, max_speed_mph = excluded.max_speed_mph,
    observed_readings = excluded.observed_readings,
    filled_readings = excluded.filled_readings,
    missing_readings = excluded.missing_readings,
    duplicated_readings = excluded.duplicated_readings
WHERE h IS DISTINCT FROM excluded
"""
COUNT_ROWS = """
SELECT
    (SELECT count(*) FROM traffic.data_sources WHERE id = %(source)s),
    (SELECT count(*) FROM traffic.sensors WHERE data_source_id = %(source)s),
    (SELECT count(*) FROM traffic.sensor_connections c
        JOIN traffic.sensors s ON s.id = c.from_sensor_id
        WHERE s.data_source_id = %(source)s),
    (SELECT count(*) FROM traffic.hourly_speeds h
        JOIN traffic.sensors s ON s.id = h.sensor_id
        WHERE s.data_source_id = %(source)s)
"""
STAGING_TABLES = """
CREATE TEMP TABLE new_sensors (
    sensor_id text, name text, freeway integer, direction text, lane_type text,
    lanes smallint, length_miles double precision, absolute_postmile double precision,
    latitude double precision, longitude double precision
) ON COMMIT DROP;
CREATE TEMP TABLE new_connections (
    from_sensor_id text, to_sensor_id text, weight double precision
) ON COMMIT DROP;
CREATE TEMP TABLE new_hours (
    sensor_id text, hour_start timestamptz, mean_speed_mph double precision,
    mean_speed_kmh double precision, min_speed_mph double precision,
    max_speed_mph double precision, observed_readings smallint,
    filled_readings smallint, missing_readings smallint, duplicated_readings smallint
) ON COMMIT DROP;
"""


def create_database_engine(settings: DatabaseSettings | None = None) -> Engine:
    settings = settings or DatabaseSettings()
    url = URL.create(
        "postgresql+psycopg",
        username=settings.postgres_user,
        password=settings.postgres_password.get_secret_value(),
        host=settings.postgres_host,
        port=settings.postgres_port,
        database=settings.postgres_db,
    )
    return create_engine(url, connect_args={"connect_timeout": 5})


def migrate(connection: Connection) -> None:
    config = Config(ALEMBIC_FILE)
    config.attributes["connection"] = connection
    command.upgrade(config, "head")


def copy_table(cursor: Cursor, name: str, table: pa.Table) -> None:
    buffer = io.BytesIO()
    pyarrow.csv.write_csv(table, buffer)
    statement = sql.SQL("COPY {} ({}) FROM STDIN (FORMAT csv, HEADER)").format(
        sql.Identifier(name), sql.SQL(", ").join(map(sql.Identifier, table.column_names))
    )
    with cursor.copy(statement) as copy:
        copy.write(buffer.getbuffer())


def save_source(cursor: Cursor, first: str, last: str) -> int:
    cursor.execute(
        SAVE_SOURCE,
        {
            "slug": dataset.SLUG,
            "title": dataset.TITLE,
            "label": dataset.LABEL,
            "region": dataset.REGION,
            "url": dataset.RECORD_URL,
            "doi": dataset.DOI,
            "licence": dataset.LICENCE,
            "licence_url": dataset.LICENCE_URL,
            "files": json.dumps([asdict(file) for file in dataset.FILES]),
            "time_zone": dataset.TIMEZONE,
            "first": first,
            "last": last,
        },
    )
    row = cursor.fetchone()
    assert row is not None
    return row[0]


def load_tables(cursor: Cursor, paths: Paths) -> dict[str, int]:
    partitions = list_partitions(paths)
    splits = json.loads(paths.splits.read_text(encoding="utf-8"))
    # The hours in the files are in UTC and carry no zone.
    cursor.execute("SET LOCAL TIME ZONE 'UTC'")
    cursor.execute(STAGING_TABLES)
    for name, path in (
        ("new_sensors", paths.sensors),
        ("new_connections", paths.connections),
    ):
        frame = pd.read_parquet(path)
        copy_table(cursor, name, pa.Table.from_pandas(frame, preserve_index=False))
    for partition in partitions:
        copy_table(cursor, "new_hours", aggregate_hours(partition))

    source = {
        "source": save_source(
            cursor, splits["train"]["start_utc"], splits["test"]["end_utc"]
        )
    }
    changed = 0
    for statement in (
        DELETE_SENSORS,
        SAVE_SENSORS,
        NEW_CONNECTIONS,
        DELETE_CONNECTIONS,
        SAVE_CONNECTIONS,
        NEW_HOURS,
        DELETE_HOURS,
        SAVE_HOURS,
    ):
        cursor.execute(statement, source)
        if statement.lstrip().startswith(("DELETE", "INSERT")):
            changed += cursor.rowcount
    cursor.execute(COUNT_ROWS, source)
    counts = cursor.fetchone()
    assert counts is not None
    names = ("data_sources", "sensors", "sensor_connections", "hourly_speeds")
    return dict(zip(names, counts, strict=True)) | {"changed_rows": changed}


def load(paths: Paths, engine: Engine | None = None) -> dict[str, int]:
    """Bring the database in line with the cleaned files, all or nothing."""
    try:
        with (engine or create_database_engine()).begin() as connection:
            migrate(connection)
            with connection.connection.cursor() as cursor:
                return load_tables(cursor, paths)
    except OperationalError as exc:
        raise PipelineError(
            "PostgreSQL cannot be reached. Start it with `docker compose up -d --wait` "
            f"and check the POSTGRES_ variables in .env. ({exc.orig})"
        ) from exc
