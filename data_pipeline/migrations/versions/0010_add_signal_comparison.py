"""Add the comparison of signal plans."""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

STATEMENTS = """
CREATE TABLE simulation.signal_studies (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    network_id integer NOT NULL UNIQUE REFERENCES network.networks ON DELETE CASCADE,
    network_sha256 text NOT NULL,
    simulation_version text NOT NULL,
    version text NOT NULL,
    content_sha256 text NOT NULL,
    program text NOT NULL,
    generated_at timestamptz NOT NULL,
    details jsonb NOT NULL,
    loaded_at timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE simulation.signal_studies
    IS 'The comparison of signal plans for a network. A new comparison replaces the previous one';
COMMENT ON COLUMN simulation.signal_studies.network_sha256
    IS 'Extract the simulation used. The results are outdated for another network';
COMMENT ON COLUMN simulation.signal_studies.simulation_version
    IS 'Roads and assumptions of the simulated weekday. The results are outdated for another one';
COMMENT ON COLUMN simulation.signal_studies.content_sha256
    IS 'Loading the same content again changes nothing';
COMMENT ON COLUMN simulation.signal_studies.details
    IS 'All signals of the study area, rules, cases, seeds and tuning';

CREATE TABLE simulation.signal_junctions (
    study_id integer NOT NULL REFERENCES simulation.signal_studies ON DELETE CASCADE,
    key text NOT NULL,
    position smallint NOT NULL,
    name text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('mapped', 'guessed', 'hypothetical')),
    reason text NOT NULL,
    location geometry(Point, 4326) NOT NULL,
    phases smallint NOT NULL CHECK (phases >= 2),
    approaches jsonb NOT NULL,
    PRIMARY KEY (study_id, key)
);
COMMENT ON TABLE simulation.signal_junctions IS 'Junctions at which the plans are compared';
COMMENT ON COLUMN simulation.signal_junctions.kind
    IS 'A hypothetical signal does not exist. A guessed one was added by the network tool';

CREATE TABLE simulation.signal_plans (
    study_id integer NOT NULL,
    junction_key text NOT NULL,
    case_key text NOT NULL,
    plan text NOT NULL CHECK (plan IN ('default', 'fixed', 'actuated', 'max_pressure')),
    timing jsonb NOT NULL,
    greens jsonb NOT NULL,
    PRIMARY KEY (study_id, junction_key, case_key, plan),
    FOREIGN KEY (study_id, junction_key)
        REFERENCES simulation.signal_junctions ON DELETE CASCADE
);
COMMENT ON TABLE simulation.signal_plans
    IS 'Times of each plan from the tuning seeds, and the greens it showed on the other seeds';

CREATE TABLE simulation.signal_area_results (
    study_id integer NOT NULL REFERENCES simulation.signal_studies ON DELETE CASCADE,
    case_key text NOT NULL,
    scope text NOT NULL CHECK (scope IN ('mapped', 'hypothetical')),
    plan text NOT NULL CHECK (plan IN ('fixed', 'actuated', 'max_pressure')),
    verdict text NOT NULL CHECK (verdict IN ('better', 'worse', 'not_clear')),
    results jsonb NOT NULL,
    PRIMARY KEY (study_id, case_key, scope, plan)
);
COMMENT ON TABLE simulation.signal_area_results
    IS 'Effect of a plan on the whole study area, compared with the junctions as simulated so far';
COMMENT ON COLUMN simulation.signal_area_results.verdict
    IS 'From the average travel time of all trips. Not clear means within the spread of chance';

CREATE TABLE simulation.signal_approach_results (
    study_id integer NOT NULL,
    case_key text NOT NULL,
    plan text NOT NULL CHECK (plan IN ('fixed', 'actuated', 'max_pressure')),
    junction_key text NOT NULL,
    approach text NOT NULL,
    results jsonb NOT NULL,
    PRIMARY KEY (study_id, case_key, plan, junction_key, approach),
    FOREIGN KEY (study_id, junction_key)
        REFERENCES simulation.signal_junctions ON DELETE CASCADE
);
COMMENT ON TABLE simulation.signal_approach_results
    IS 'Waiting, queues, stops and throughput of each approach, with the spread between seeds';
"""


def upgrade() -> None:
    op.execute(STATEMENTS)


def downgrade() -> None:
    op.execute(
        "DROP TABLE simulation.signal_approach_results, simulation.signal_area_results, "
        "simulation.signal_plans, simulation.signal_junctions, simulation.signal_studies"
    )
