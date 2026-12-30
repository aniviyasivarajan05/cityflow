"""Store free-flow speeds, congestion and time patterns."""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

# Hourly speeds are derived from the cleaned files and now follow other rules. The table
# is emptied, and the next load fills it again.
UPGRADE = """
TRUNCATE traffic.hourly_speeds;
ALTER TABLE traffic.hourly_speeds
    DROP CONSTRAINT hourly_speeds_check,
    ADD COLUMN analysed_readings smallint NOT NULL,
    ADD COLUMN congested_readings smallint NOT NULL,
    ADD CONSTRAINT hourly_speeds_mean_check
        CHECK ((mean_speed_mph IS NULL) = (analysed_readings = 0)),
    ADD CONSTRAINT hourly_speeds_congested_check
        CHECK (congested_readings BETWEEN 0 AND analysed_readings);
COMMENT ON COLUMN traffic.hourly_speeds.analysed_readings
    IS 'Observed readings that are not duplicated. Only these make up the speeds.';

ALTER TABLE traffic.sensors ADD COLUMN free_flow_kmh double precision;

CREATE TABLE traffic.daily_sensor_speeds (
    sensor_id integer NOT NULL REFERENCES traffic.sensors ON DELETE CASCADE,
    local_date date NOT NULL,
    total_readings smallint NOT NULL,
    analysed_readings smallint NOT NULL,
    congested_readings smallint NOT NULL,
    speed_sum_kmh double precision NOT NULL,
    PRIMARY KEY (sensor_id, local_date),
    CHECK (analysed_readings BETWEEN 0 AND total_readings),
    CHECK (congested_readings BETWEEN 0 AND analysed_readings)
);
CREATE INDEX daily_sensor_speeds_date_idx ON traffic.daily_sensor_speeds (local_date);

CREATE TABLE traffic.network_hours (
    data_source_id integer NOT NULL REFERENCES traffic.data_sources ON DELETE CASCADE,
    hour_start timestamptz NOT NULL,
    local_date date NOT NULL,
    local_hour smallint NOT NULL CHECK (local_hour BETWEEN 0 AND 23),
    iso_weekday smallint NOT NULL CHECK (iso_weekday BETWEEN 1 AND 7),
    total_readings integer NOT NULL,
    analysed_readings integer NOT NULL,
    congested_readings integer NOT NULL,
    speed_sum_kmh double precision NOT NULL,
    PRIMARY KEY (data_source_id, hour_start)
);

CREATE TABLE traffic.daily_speed_bins (
    data_source_id integer NOT NULL REFERENCES traffic.data_sources ON DELETE CASCADE,
    local_date date NOT NULL,
    from_kmh smallint NOT NULL,
    readings integer NOT NULL,
    PRIMARY KEY (data_source_id, local_date, from_kmh)
);

CREATE TABLE traffic.analysis_results (
    data_source_id integer NOT NULL REFERENCES traffic.data_sources ON DELETE CASCADE,
    name text NOT NULL,
    value jsonb NOT NULL,
    PRIMARY KEY (data_source_id, name)
);
"""

DOWNGRADE = """
DROP TABLE traffic.analysis_results, traffic.daily_speed_bins, traffic.network_hours,
    traffic.daily_sensor_speeds;
ALTER TABLE traffic.sensors DROP COLUMN free_flow_kmh;
TRUNCATE traffic.hourly_speeds;
ALTER TABLE traffic.hourly_speeds
    DROP COLUMN analysed_readings,
    DROP COLUMN congested_readings,
    ADD CONSTRAINT hourly_speeds_check
        CHECK ((mean_speed_mph IS NULL) = (observed_readings + filled_readings = 0));
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)
