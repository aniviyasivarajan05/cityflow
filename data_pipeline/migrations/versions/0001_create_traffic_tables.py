"""Create the tables for historical traffic data."""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

STATEMENTS = """
CREATE EXTENSION IF NOT EXISTS postgis;

CREATE SCHEMA traffic;

CREATE TABLE traffic.data_sources (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    slug text NOT NULL UNIQUE,
    title text NOT NULL,
    label text NOT NULL CHECK (label IN ('historical', 'live')),
    region text NOT NULL,
    url text NOT NULL,
    doi text NOT NULL,
    licence text NOT NULL,
    licence_url text NOT NULL,
    files jsonb NOT NULL,
    time_zone text NOT NULL,
    first_reading_at timestamptz NOT NULL,
    last_reading_at timestamptz NOT NULL,
    loaded_at timestamptz NOT NULL DEFAULT now()
);
COMMENT ON COLUMN traffic.data_sources.files IS 'Name and MD5 checksum of each file';

CREATE TABLE traffic.sensors (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    data_source_id integer NOT NULL REFERENCES traffic.data_sources ON DELETE CASCADE,
    external_id text NOT NULL,
    name text,
    freeway integer NOT NULL,
    direction text NOT NULL,
    lane_type text NOT NULL,
    lanes smallint NOT NULL,
    length_miles double precision,
    absolute_postmile double precision,
    location geometry(Point, 4326) NOT NULL,
    UNIQUE (data_source_id, external_id)
);
CREATE INDEX sensors_location_idx ON traffic.sensors USING gist (location);

CREATE TABLE traffic.sensor_connections (
    from_sensor_id integer NOT NULL REFERENCES traffic.sensors ON DELETE CASCADE,
    to_sensor_id integer NOT NULL REFERENCES traffic.sensors ON DELETE CASCADE,
    weight double precision NOT NULL CHECK (weight > 0 AND weight <= 1),
    PRIMARY KEY (from_sensor_id, to_sensor_id),
    CHECK (from_sensor_id <> to_sensor_id)
);
CREATE INDEX sensor_connections_to_idx ON traffic.sensor_connections (to_sensor_id);
COMMENT ON COLUMN traffic.sensor_connections.weight
    IS 'Closeness by road distance from 0 to 1, as published. Not a distance.';

CREATE TABLE traffic.hourly_speeds (
    sensor_id integer NOT NULL REFERENCES traffic.sensors ON DELETE CASCADE,
    hour_start timestamptz NOT NULL,
    mean_speed_mph double precision,
    mean_speed_kmh double precision,
    min_speed_mph double precision,
    max_speed_mph double precision,
    observed_readings smallint NOT NULL,
    filled_readings smallint NOT NULL,
    missing_readings smallint NOT NULL,
    PRIMARY KEY (sensor_id, hour_start),
    CHECK ((mean_speed_mph IS NULL) = (observed_readings + filled_readings = 0))
);
CREATE INDEX hourly_speeds_hour_idx ON traffic.hourly_speeds (hour_start);
"""


def upgrade() -> None:
    op.execute(STATEMENTS)


def downgrade() -> None:
    # The PostGIS extension stays, because other parts of the database may use it.
    op.execute("DROP SCHEMA traffic CASCADE")
