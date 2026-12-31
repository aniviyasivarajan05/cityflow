"""Add alerts of unusual traffic and the forecast quality by congestion level."""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

STATEMENTS = """
CREATE TABLE traffic.forecast_level_results (
    run_id integer PRIMARY KEY REFERENCES traffic.forecast_runs ON DELETE CASCADE,
    results jsonb NOT NULL,
    loaded_at timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE traffic.forecast_level_results
    IS 'How well the stored test forecasts predict the congestion levels';

CREATE SCHEMA alerts;
COMMENT ON SCHEMA alerts IS 'Unusual traffic in historical and in simulated data';

CREATE TABLE alerts.sources (
    source text PRIMARY KEY CHECK (source IN ('historical_replay', 'simulated')),
    version text NOT NULL,
    details jsonb NOT NULL,
    loaded_at timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE alerts.sources
    IS 'Method, settings and evaluation behind the alerts of each source';
COMMENT ON COLUMN alerts.sources.version
    IS 'Changes with the data and the settings of the detection';

CREATE TABLE alerts.alerts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    source text NOT NULL REFERENCES alerts.sources ON DELETE CASCADE,
    key text NOT NULL,
    kind text NOT NULL CHECK (kind IN (
        'sudden_drop', 'unusual_congestion', 'missing_data', 'stuck_sensor'
    )),
    severity text NOT NULL CHECK (severity IN ('low', 'medium', 'high')),
    level text CHECK (level IN ('free', 'slow', 'congested', 'severe')),
    started_at timestamptz,
    detected_at timestamptz,
    ended_at timestamptz,
    simulated_day integer,
    start_minute smallint,
    detected_minute smallint,
    end_minute smallint,
    place text NOT NULL,
    location geometry(Point, 4326) NOT NULL,
    places jsonb NOT NULL,
    reason text NOT NULL,
    figures jsonb NOT NULL,
    series jsonb NOT NULL,
    outdated boolean NOT NULL DEFAULT false,
    status text NOT NULL DEFAULT 'new'
        CHECK (status IN ('new', 'confirmed', 'dismissed', 'closed')),
    status_changed_at timestamptz,
    UNIQUE (source, key),
    -- Simulated days have no date, so they can never be taken for observed ones.
    CHECK (CASE source
        WHEN 'historical_replay' THEN
            num_nonnulls(simulated_day, start_minute, detected_minute, end_minute) = 0
            AND started_at <= detected_at AND started_at < ended_at
            AND num_nonnulls(started_at, detected_at, ended_at) = 3
        ELSE num_nonnulls(started_at, detected_at, ended_at) = 0
            AND start_minute <= detected_minute AND start_minute < end_minute
            AND num_nonnulls(simulated_day, start_minute, detected_minute, end_minute) = 4
    END),
    CHECK (status = 'new' OR status_changed_at IS NOT NULL)
);
CREATE INDEX alerts_historical_idx ON alerts.alerts (source, started_at DESC, id);
CREATE INDEX alerts_simulated_idx ON alerts.alerts (source, simulated_day, start_minute, id);
COMMENT ON TABLE alerts.alerts
    IS 'Unusual traffic. The cause is unknown, so an alert is not an accident';
COMMENT ON COLUMN alerts.alerts.key
    IS 'Stays the same for the same alert, so a repeated load changes nothing';
COMMENT ON COLUMN alerts.alerts.detected_at
    IS 'End of the reading with which the alert was raised';
COMMENT ON COLUMN alerts.alerts.simulated_day IS 'Seed of the simulated day';
COMMENT ON COLUMN alerts.alerts.places IS 'Sensors or road segments with their own times';
COMMENT ON COLUMN alerts.alerts.outdated
    IS 'No longer found by the detection, and kept because somebody changed its status';

CREATE TABLE alerts.status_changes (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    alert_id uuid NOT NULL REFERENCES alerts.alerts ON DELETE CASCADE,
    from_status text NOT NULL,
    to_status text NOT NULL
        CHECK (to_status IN ('new', 'confirmed', 'dismissed', 'closed')),
    note text CHECK (length(note) BETWEEN 1 AND 500),
    changed_at timestamptz NOT NULL DEFAULT now(),
    CHECK (from_status <> to_status)
);
CREATE INDEX status_changes_alert_idx ON alerts.status_changes (alert_id, id);
COMMENT ON TABLE alerts.status_changes
    IS 'History of every status. There are no user accounts, so nobody is named';
"""


def upgrade() -> None:
    op.execute(STATEMENTS)


def downgrade() -> None:
    op.execute("DROP SCHEMA alerts CASCADE; DROP TABLE traffic.forecast_level_results")
