import io
import json
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.csv
import pyarrow.parquet as pq
from alembic import command
from alembic.config import Config
from psycopg import Cursor, sql
from sqlalchemy import URL, Connection, Engine, create_engine
from sqlalchemy.exc import OperationalError

from data_pipeline import dataset
from data_pipeline.config import DatabaseSettings, Paths
from data_pipeline.errors import PipelineError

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
    length_miles, absolute_postmile, location, free_flow_kmh
)
SELECT %(source)s, sensor_id, name, freeway, direction, lane_type, lanes,
    length_miles, absolute_postmile, ST_SetSRID(ST_MakePoint(longitude, latitude), 4326),
    free_flow_kmh
FROM new_sensors
ON CONFLICT (data_source_id, external_id) DO UPDATE SET
    name = excluded.name, freeway = excluded.freeway, direction = excluded.direction,
    lane_type = excluded.lane_type, lanes = excluded.lanes,
    length_miles = excluded.length_miles,
    absolute_postmile = excluded.absolute_postmile, location = excluded.location,
    free_flow_kmh = excluded.free_flow_kmh
WHERE (s.name, s.freeway, s.direction, s.lane_type, s.lanes, s.length_miles,
    s.absolute_postmile, s.location::bytea, s.free_flow_kmh)
IS DISTINCT FROM (excluded.name, excluded.freeway, excluded.direction,
    excluded.lane_type, excluded.lanes, excluded.length_miles,
    excluded.absolute_postmile, excluded.location::bytea, excluded.free_flow_kmh)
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
COUNT_ROWS = """
SELECT
    (SELECT count(*) FROM traffic.data_sources WHERE id = %(source)s),
    (SELECT count(*) FROM traffic.sensors WHERE data_source_id = %(source)s),
    (SELECT count(*) FROM traffic.sensor_connections c
        JOIN traffic.sensors s ON s.id = c.from_sensor_id
        WHERE s.data_source_id = %(source)s)
"""
STAGING_TABLES = """
CREATE TEMP TABLE new_sensors (
    sensor_id text, name text, freeway integer, direction text, lane_type text,
    lanes smallint, length_miles double precision, absolute_postmile double precision,
    latitude double precision, longitude double precision,
    free_flow_kmh double precision
) ON COMMIT DROP;
CREATE TEMP TABLE new_connections (
    from_sensor_id text, to_sensor_id text, weight double precision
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


@dataclass(frozen=True)
class DerivedTable:
    """A table filled from one analysis file, as calculated values without own ids."""

    name: str
    keys: tuple[str, ...]
    per_sensor: bool


DERIVED_TABLES = (
    DerivedTable("hourly_speeds", ("sensor_id", "hour_start"), per_sensor=True),
    DerivedTable("daily_sensor_speeds", ("sensor_id", "local_date"), per_sensor=True),
    DerivedTable("network_hours", ("data_source_id", "hour_start"), per_sensor=False),
    DerivedTable(
        "daily_speed_bins", ("data_source_id", "local_date", "from_kmh"), per_sensor=False
    ),
    DerivedTable("analysis_results", ("data_source_id", "name"), per_sensor=False),
)


def join_names(names: Sequence[str], pattern: str, separator: str) -> sql.Composed:
    return sql.SQL(separator).join(
        sql.SQL(pattern).format(name=sql.Identifier(name)) for name in names
    )


def sync_rows(
    cursor: Cursor,
    target: sql.Identifier,
    staging: str,
    keys: Sequence[str],
    rows: pa.Table,
    owned: sql.Composable,
    source: int,
) -> tuple[int, int]:
    """Make the owned part of a table equal to the rows.

    Rows without a change are left alone. Returns the row count and the rows changed.
    """
    table = sql.Identifier(staging)
    cursor.execute(
        sql.SQL(
            "CREATE TEMP TABLE {} (LIKE {} INCLUDING DEFAULTS) ON COMMIT DROP"
        ).format(table, target)
    )
    copy_table(cursor, staging, rows)
    cursor.execute(
        sql.SQL(
            "DELETE FROM {} t WHERE {} AND NOT EXISTS (SELECT FROM {} n WHERE {})"
        ).format(target, owned, table, join_names(keys, "n.{name} = t.{name}", " AND ")),
        {"source": source},
    )
    changed = cursor.rowcount
    names = rows.column_names
    values = [name for name in names if name not in keys]
    cursor.execute(
        sql.SQL(
            "INSERT INTO {target} AS t ({names}) SELECT {names} FROM {staging} "
            "ON CONFLICT ({keys}) DO UPDATE SET {updates} "
            "WHERE ROW({current}) IS DISTINCT FROM ROW({new})"
        ).format(
            target=target,
            staging=table,
            names=join_names(names, "{name}", ", "),
            keys=join_names(keys, "{name}", ", "),
            updates=join_names(values, "{name} = excluded.{name}", ", "),
            current=join_names(values, "t.{name}", ", "),
            new=join_names(values, "excluded.{name}", ", "),
        )
    )
    return rows.num_rows, changed + cursor.rowcount


def sync_table(
    cursor: Cursor, table: DerivedTable, rows: pa.Table, source: int
) -> tuple[int, int]:
    owned = sql.SQL(
        "t.sensor_id IN (SELECT id FROM traffic.sensors WHERE data_source_id = %(source)s)"
        if table.per_sensor
        else "t.data_source_id = %(source)s"
    )
    target = sql.Identifier("traffic", table.name)
    return sync_rows(cursor, target, f"new_{table.name}", table.keys, rows, owned, source)


def read_derived(path: Path, table: DerivedTable, sensors: dict[str, int], source: int) -> pa.Table:
    rows = pq.read_table(path / f"{table.name}.parquet")
    if not table.per_sensor:
        owner = pa.array(np.full(rows.num_rows, source, dtype=np.int32))
        return rows.add_column(0, "data_source_id", owner)
    ids = rows["sensor_id"].to_pandas().map(sensors).to_numpy(np.int32)
    return rows.set_column(0, "sensor_id", pa.array(ids))


def load_tables(cursor: Cursor, paths: Paths) -> dict[str, int]:
    if not paths.analysis_results.is_file():
        raise PipelineError("There is no analysis. Run the analyse command first.")
    splits = json.loads(paths.splits.read_text(encoding="utf-8"))
    # The hours in the files are in UTC and carry no zone.
    cursor.execute("SET LOCAL TIME ZONE 'UTC'")
    cursor.execute(STAGING_TABLES)
    free_flow = pd.read_parquet(paths.analysis / "sensors.parquet")
    sensors = pd.read_parquet(paths.sensors).merge(free_flow, on="sensor_id", how="left")
    for name, frame in (
        ("new_sensors", sensors),
        ("new_connections", pd.read_parquet(paths.connections)),
    ):
        copy_table(cursor, name, pa.Table.from_pandas(frame, preserve_index=False))

    source_id = save_source(
        cursor, splits["train"]["start_utc"], splits["test"]["end_utc"]
    )
    source = {"source": source_id}
    changed = 0
    for statement in (
        DELETE_SENSORS,
        SAVE_SENSORS,
        NEW_CONNECTIONS,
        DELETE_CONNECTIONS,
        SAVE_CONNECTIONS,
    ):
        cursor.execute(statement, source)
        if statement.lstrip().startswith(("DELETE", "INSERT")):
            changed += cursor.rowcount
    cursor.execute(COUNT_ROWS, source)
    row = cursor.fetchone()
    assert row is not None
    counts = dict(zip(("data_sources", "sensors", "sensor_connections"), row, strict=True))

    cursor.execute(
        "SELECT external_id, id FROM traffic.sensors WHERE data_source_id = %(source)s",
        source,
    )
    sensor_keys = dict(cursor.fetchall())
    for table in DERIVED_TABLES:
        rows = read_derived(paths.analysis, table, sensor_keys, source_id)
        counts[table.name], table_changes = sync_table(cursor, table, rows, source_id)
        changed += table_changes
    return counts | {"changed_rows": changed}


@contextmanager
def open_transaction(engine: Engine | None = None) -> Iterator[Cursor]:
    """Apply the migrations, then commit all changes made with the cursor or none."""
    try:
        with (engine or create_database_engine()).begin() as connection:
            migrate(connection)
            with connection.connection.cursor() as cursor:
                yield cursor
    except OperationalError as exc:
        raise PipelineError(
            "PostgreSQL cannot be reached. Start it with `docker compose up -d --wait` "
            f"and check the POSTGRES_ variables in .env. ({exc.orig})"
        ) from exc


def load(paths: Paths, engine: Engine | None = None) -> dict[str, int]:
    """Bring the database in line with the cleaned files, all or nothing."""
    with open_transaction(engine) as cursor:
        return load_tables(cursor, paths)
