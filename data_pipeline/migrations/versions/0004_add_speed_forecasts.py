"""Store speed forecasts of past times with the speeds observed later."""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

UPGRADE = """
CREATE TABLE traffic.forecast_runs (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    data_source_id integer NOT NULL REFERENCES traffic.data_sources ON DELETE CASCADE,
    model_name text NOT NULL,
    model_version text NOT NULL,
    data_version text NOT NULL,
    issue_interval_minutes smallint NOT NULL CHECK (issue_interval_minutes > 0),
    default_issued_at timestamptz NOT NULL,
    details jsonb NOT NULL,
    loaded_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (data_source_id, model_name, model_version, data_version)
);
COMMENT ON COLUMN traffic.forecast_runs.default_issued_at
    IS 'Issue time that is shown first';
COMMENT ON COLUMN traffic.forecast_runs.details
    IS 'Description, evaluation results and main factors of the model';

CREATE TABLE traffic.forecast_sensors (
    run_id integer NOT NULL REFERENCES traffic.forecast_runs ON DELETE CASCADE,
    sensor_id integer NOT NULL REFERENCES traffic.sensors ON DELETE CASCADE,
    free_flow_kmh real NOT NULL,
    PRIMARY KEY (run_id, sensor_id)
);
COMMENT ON COLUMN traffic.forecast_sensors.free_flow_kmh
    IS 'From the training period only, unlike the speed in traffic.sensors';

-- Columns are ordered by size, which avoids padding.
CREATE TABLE traffic.speed_forecasts (
    issued_at timestamptz NOT NULL,
    target_at timestamptz NOT NULL,
    run_id integer NOT NULL REFERENCES traffic.forecast_runs ON DELETE CASCADE,
    sensor_id integer NOT NULL REFERENCES traffic.sensors ON DELETE CASCADE,
    speed_kmh real NOT NULL,
    lower_kmh real NOT NULL,
    upper_kmh real NOT NULL,
    observed_kmh real,
    horizon_minutes smallint NOT NULL CHECK (horizon_minutes > 0),
    evaluated boolean NOT NULL,
    PRIMARY KEY (run_id, issued_at, horizon_minutes, sensor_id),
    CHECK (target_at - issued_at = horizon_minutes * interval '1 minute'),
    CHECK (lower_kmh <= speed_kmh AND speed_kmh <= upper_kmh),
    CHECK (observed_kmh IS NOT NULL OR NOT evaluated)
);
COMMENT ON COLUMN traffic.speed_forecasts.observed_kmh
    IS 'Empty if the reading at the target time is missing, filled, invalid or duplicated';
COMMENT ON COLUMN traffic.speed_forecasts.evaluated
    IS 'Whether the evaluation of the model includes this forecast';

CREATE TABLE traffic.observed_speeds (
    hour_start timestamptz NOT NULL,
    run_id integer NOT NULL REFERENCES traffic.forecast_runs ON DELETE CASCADE,
    sensor_id integer NOT NULL REFERENCES traffic.sensors ON DELETE CASCADE,
    speeds_kmh real[] NOT NULL CHECK (cardinality(speeds_kmh) = 12),
    PRIMARY KEY (run_id, hour_start, sensor_id)
);
COMMENT ON COLUMN traffic.observed_speeds.speeds_kmh
    IS 'Twelve five-minute readings. Empty if missing, filled, invalid or duplicated';
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(
        "DROP TABLE traffic.observed_speeds, traffic.speed_forecasts, "
        "traffic.forecast_sensors, traffic.forecast_runs"
    )
