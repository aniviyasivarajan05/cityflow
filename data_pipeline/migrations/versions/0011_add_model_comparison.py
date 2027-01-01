"""Add the comparison of neural networks with the existing forecasting models."""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

STATEMENTS = """
CREATE TABLE traffic.forecast_model_comparisons (
    run_id integer PRIMARY KEY REFERENCES traffic.forecast_runs ON DELETE CASCADE,
    version text NOT NULL,
    results jsonb NOT NULL,
    loaded_at timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE traffic.forecast_model_comparisons
    IS 'Errors of all models on the test period of the run. A new comparison replaces the old one';
COMMENT ON COLUMN traffic.forecast_model_comparisons.version
    IS 'Changes with the settings, the inputs and the data of the neural networks';
"""


def upgrade() -> None:
    op.execute(STATEMENTS)


def downgrade() -> None:
    op.execute("DROP TABLE traffic.forecast_model_comparisons")
