"""Add scenarios with closed roads for the Digital Twin."""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

STATEMENTS = """
CREATE TABLE simulation.twin_settings (
    network_id integer PRIMARY KEY REFERENCES network.networks ON DELETE CASCADE,
    network_sha256 text NOT NULL,
    version text NOT NULL,
    settings jsonb NOT NULL,
    graph jsonb NOT NULL,
    loaded_at timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE simulation.twin_settings
    IS 'Demand levels, limits and connections against which new scenarios are checked';
COMMENT ON COLUMN simulation.twin_settings.version
    IS 'Changes with the roads, the assumptions and the demand levels';

CREATE TABLE simulation.scenarios (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    network_id integer NOT NULL REFERENCES network.networks ON DELETE CASCADE,
    version text NOT NULL,
    name text NOT NULL CHECK (length(name) BETWEEN 1 AND 100),
    example boolean NOT NULL DEFAULT false,
    closures jsonb NOT NULL,
    closure_start smallint NOT NULL,
    closure_end smallint NOT NULL,
    window_start smallint NOT NULL,
    window_end smallint NOT NULL,
    level text NOT NULL,
    state text NOT NULL DEFAULT 'queued'
        CHECK (state IN ('queued', 'running', 'finished', 'failed', 'cancelled')),
    cancel_requested boolean NOT NULL DEFAULT false,
    attempts smallint NOT NULL DEFAULT 0,
    progress real NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 1),
    step text,
    error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    finished_at timestamptz,
    seconds real,
    baseline_reused boolean,
    results jsonb,
    CHECK (window_start <= closure_start AND closure_start < closure_end
        AND closure_end <= window_end),
    CHECK ((state = 'finished') = (results IS NOT NULL)),
    CHECK ((state = 'failed') = (error IS NOT NULL))
);
-- The same scenario is only simulated again if it failed or was cancelled.
CREATE UNIQUE INDEX scenarios_content_idx ON simulation.scenarios (
    network_id, version, closures, closure_start, closure_end, window_start, window_end, level
) WHERE state IN ('queued', 'running', 'finished');
CREATE INDEX scenarios_created_idx ON simulation.scenarios (network_id, created_at DESC);
COMMENT ON TABLE simulation.scenarios
    IS 'Closed roads in the simulation and the comparison with the same traffic without them';
COMMENT ON COLUMN simulation.scenarios.closures
    IS 'Closed segments in ascending order, each with its direction';
COMMENT ON COLUMN simulation.scenarios.closure_start
    IS 'Minutes after midnight, local time, as in the other time columns';

CREATE TABLE simulation.scenario_segments (
    scenario_id uuid NOT NULL REFERENCES simulation.scenarios ON DELETE CASCADE,
    segment_id bigint NOT NULL,
    vehicles_before real NOT NULL,
    vehicles_after real NOT NULL,
    vehicles_change_sd real,
    vehicles_clear boolean NOT NULL,
    speed_kmh_before real,
    speed_kmh_after real,
    standing_before real NOT NULL,
    standing_after real NOT NULL,
    standing_change_sd real,
    standing_clear boolean NOT NULL,
    PRIMARY KEY (scenario_id, segment_id)
);
COMMENT ON TABLE simulation.scenario_segments
    IS 'Traffic in the time window by road, without and with the closure';
COMMENT ON COLUMN simulation.scenario_segments.vehicles_clear
    IS 'Whether the difference is larger than the variation between the seeds';
"""


def upgrade() -> None:
    op.execute(STATEMENTS)


def downgrade() -> None:
    op.execute(
        "DROP TABLE simulation.scenario_segments, simulation.scenarios, "
        "simulation.twin_settings"
    )
