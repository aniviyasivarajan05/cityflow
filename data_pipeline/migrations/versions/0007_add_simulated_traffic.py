"""Add simulated traffic for the road network."""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

STATEMENTS = """
CREATE SCHEMA simulation;
COMMENT ON SCHEMA simulation
    IS 'Results of a traffic simulation. Nothing in this schema is a measurement';

CREATE TABLE simulation.runs (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    network_id integer NOT NULL UNIQUE REFERENCES network.networks ON DELETE CASCADE,
    network_sha256 text NOT NULL,
    version text NOT NULL,
    program text NOT NULL,
    start_minute smallint NOT NULL,
    end_minute smallint NOT NULL,
    interval_minutes smallint NOT NULL CHECK (interval_minutes > 0),
    few_vehicles real NOT NULL,
    assumptions jsonb NOT NULL,
    results jsonb NOT NULL,
    loaded_at timestamptz NOT NULL DEFAULT now(),
    CHECK (start_minute < end_minute)
);
COMMENT ON TABLE simulation.runs
    IS 'The simulated weekday of a network. A new simulation replaces the previous one';
COMMENT ON COLUMN simulation.runs.network_sha256
    IS 'Extract the simulation used. The results are not shown for another network';
COMMENT ON COLUMN simulation.runs.few_vehicles
    IS 'Intervals with fewer vehicles have no reliable speed';

CREATE TABLE simulation.seed_runs (
    run_id integer NOT NULL REFERENCES simulation.runs ON DELETE CASCADE,
    seed integer NOT NULL,
    requested integer NOT NULL,
    inserted integer NOT NULL,
    never_entered integer NOT NULL,
    unfinished integer NOT NULL,
    teleported integer NOT NULL,
    collisions integer NOT NULL,
    gridlock_minutes integer NOT NULL,
    wall_seconds real NOT NULL,
    PRIMARY KEY (run_id, seed)
);
COMMENT ON TABLE simulation.seed_runs
    IS 'Vehicles and problems of each repetition, including the warm-up';

CREATE TABLE simulation.segments (
    run_id integer NOT NULL REFERENCES simulation.runs ON DELETE CASCADE,
    network_id integer NOT NULL,
    segment_id bigint NOT NULL,
    free_flow_kmh real,
    problem text,
    PRIMARY KEY (run_id, segment_id),
    CHECK ((free_flow_kmh IS NULL) = (problem IS NOT NULL)),
    FOREIGN KEY (network_id, segment_id) REFERENCES network.segments ON DELETE CASCADE
);
CREATE INDEX segments_segment_idx ON simulation.segments (network_id, segment_id);
COMMENT ON TABLE simulation.segments IS 'Road segments of the study area';
COMMENT ON COLUMN simulation.segments.free_flow_kmh
    IS 'Average speed of single vehicles on almost empty roads in the simulation';
COMMENT ON COLUMN simulation.segments.problem IS 'Why the segment has no results';

CREATE TABLE simulation.segment_intervals (
    run_id integer NOT NULL,
    minute smallint NOT NULL,
    segment_id bigint NOT NULL,
    vehicles real NOT NULL,
    vehicles_sd real,
    speed_kmh real,
    speed_sd real,
    speed_ratio real,
    queue_vehicles real NOT NULL,
    queue_sd real,
    waiting_seconds real,
    seeds smallint NOT NULL,
    PRIMARY KEY (run_id, minute, segment_id),
    FOREIGN KEY (run_id, segment_id) REFERENCES simulation.segments ON DELETE CASCADE
);
CREATE INDEX segment_intervals_segment_idx
    ON simulation.segment_intervals (run_id, segment_id);
COMMENT ON TABLE simulation.segment_intervals
    IS 'Averages over the seeds for both directions, with standard deviations (_sd)';
COMMENT ON COLUMN simulation.segment_intervals.minute
    IS 'Start of the interval in minutes after midnight, local time';
COMMENT ON COLUMN simulation.segment_intervals.queue_vehicles
    IS 'Average number of vehicles standing at the same time';
COMMENT ON COLUMN simulation.segment_intervals.waiting_seconds
    IS 'Average standing time per vehicle';
COMMENT ON COLUMN simulation.segment_intervals.seeds
    IS 'Seeds with traffic on the segment, over which the speed is averaged';

CREATE TABLE simulation.network_intervals (
    run_id integer NOT NULL REFERENCES simulation.runs ON DELETE CASCADE,
    minute smallint NOT NULL,
    speed_kmh real,
    speed_kmh_sd real,
    vehicles real NOT NULL,
    vehicles_sd real,
    queue_vehicles real NOT NULL,
    queue_vehicles_sd real,
    congested_share real,
    congested_share_sd real,
    PRIMARY KEY (run_id, minute)
);
COMMENT ON TABLE simulation.network_intervals
    IS 'Values of the whole study area, averaged over the seeds';
"""


def upgrade() -> None:
    op.execute(STATEMENTS)


def downgrade() -> None:
    op.execute("DROP SCHEMA simulation CASCADE")
