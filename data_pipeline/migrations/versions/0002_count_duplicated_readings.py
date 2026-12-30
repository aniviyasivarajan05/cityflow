"""Count the readings of each hour that copy an earlier day."""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE traffic.hourly_speeds
            ADD COLUMN duplicated_readings smallint NOT NULL DEFAULT 0;
        -- Only existing rows need the default. The next load corrects their value.
        ALTER TABLE traffic.hourly_speeds
            ALTER COLUMN duplicated_readings DROP DEFAULT;
        """
    )


def downgrade() -> None:
    op.execute("ALTER TABLE traffic.hourly_speeds DROP COLUMN duplicated_readings")
