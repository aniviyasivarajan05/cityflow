"""Add gates, traffic signals and turn restrictions to the road network."""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

STATEMENTS = """
CREATE TABLE network.road_points (
    network_id integer NOT NULL REFERENCES network.networks ON DELETE CASCADE,
    id bigint NOT NULL,
    osm_node_id bigint NOT NULL,
    kind text NOT NULL CHECK (kind IN ('gate', 'traffic_signals')),
    access text CHECK (access IN ('open', 'closed', 'unclear')),
    junction_id bigint,
    segment_id bigint,
    tags jsonb NOT NULL,
    location geometry(Point, 4326) NOT NULL,
    PRIMARY KEY (network_id, id),
    CHECK ((kind = 'gate') = (access IS NOT NULL)),
    CHECK ((junction_id IS NULL) <> (segment_id IS NULL)),
    FOREIGN KEY (network_id, junction_id) REFERENCES network.junctions
        DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (network_id, segment_id) REFERENCES network.segments
        DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX road_points_junction_idx ON network.road_points (network_id, junction_id);
CREATE INDEX road_points_segment_idx ON network.road_points (network_id, segment_id);
COMMENT ON TABLE network.road_points
    IS 'Gates and traffic signals, at a junction or within a segment';
COMMENT ON COLUMN network.road_points.access
    IS 'Whether cars may pass a gate. unclear: OpenStreetMap does not say';

CREATE TABLE network.turn_restrictions (
    network_id integer NOT NULL REFERENCES network.networks ON DELETE CASCADE,
    id bigint NOT NULL,
    kind text NOT NULL,
    junction_id bigint,
    from_way_id bigint,
    to_way_id bigint,
    problem text,
    PRIMARY KEY (network_id, id),
    CHECK (problem IS NOT NULL
        OR (junction_id IS NOT NULL AND from_way_id IS NOT NULL AND to_way_id IS NOT NULL)),
    FOREIGN KEY (network_id, junction_id) REFERENCES network.junctions
        DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX turn_restrictions_junction_idx
    ON network.turn_restrictions (network_id, junction_id);
COMMENT ON TABLE network.turn_restrictions
    IS 'Turns from one road to another that are forbidden (no_) or the only ones (only_)';
COMMENT ON COLUMN network.turn_restrictions.problem
    IS 'Why routing cannot apply the restriction';
"""


def upgrade() -> None:
    op.execute(STATEMENTS)


def downgrade() -> None:
    op.execute("DROP TABLE network.road_points, network.turn_restrictions")
