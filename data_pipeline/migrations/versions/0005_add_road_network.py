"""Add the road network of the city."""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

STATEMENTS = """
CREATE SCHEMA network;

CREATE TABLE network.networks (
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    city text NOT NULL UNIQUE,
    centre geometry(Point, 4326) NOT NULL,
    radius_km double precision NOT NULL CHECK (radius_km > 0),
    source jsonb NOT NULL,
    data_date timestamptz NOT NULL,
    downloaded_at timestamptz NOT NULL,
    sha256 text NOT NULL,
    results jsonb NOT NULL,
    loaded_at timestamptz NOT NULL DEFAULT now()
);
COMMENT ON COLUMN network.networks.data_date IS 'State of OpenStreetMap in the extract';
COMMENT ON COLUMN network.networks.sha256 IS 'Checksum of the raw extract';

CREATE TABLE network.junctions (
    network_id integer NOT NULL REFERENCES network.networks ON DELETE CASCADE,
    id bigint NOT NULL,
    osm_node_id bigint NOT NULL,
    kind text NOT NULL CHECK (kind IN ('junction', 'dead_end', 'connector', 'boundary')),
    degree smallint NOT NULL CHECK (degree > 0),
    name text,
    roads jsonb NOT NULL,
    routable boolean NOT NULL,
    betweenness double precision CHECK (betweenness BETWEEN 0 AND 1),
    importance_rank smallint CHECK (importance_rank > 0),
    location geometry(Point, 4326) NOT NULL,
    PRIMARY KEY (network_id, id),
    UNIQUE (network_id, importance_rank) DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX junctions_location_idx ON network.junctions USING gist (location);
COMMENT ON TABLE network.junctions
    IS 'Points where segments meet or end. The number is the OpenStreetMap node and level';
COMMENT ON COLUMN network.junctions.kind
    IS 'connector: only attributes change. boundary: beyond the radius, not complete';
COMMENT ON COLUMN network.junctions.betweenness
    IS 'Share of fastest routes through this junction. Structure, not traffic volume';

CREATE TABLE network.segments (
    network_id integer NOT NULL REFERENCES network.networks ON DELETE CASCADE,
    id bigint NOT NULL,
    osm_way_id bigint NOT NULL,
    start_id bigint NOT NULL,
    end_id bigint NOT NULL,
    road_class text NOT NULL,
    road_group text NOT NULL,
    name text,
    ref text,
    search_text text NOT NULL,
    oneway boolean NOT NULL,
    oneway_assumed boolean NOT NULL,
    lanes smallint NOT NULL CHECK (lanes > 0),
    lanes_assumed boolean NOT NULL,
    speed_kmh real NOT NULL CHECK (speed_kmh > 0),
    speed_assumed boolean NOT NULL,
    bridge boolean NOT NULL,
    bridge_assumed boolean NOT NULL,
    tunnel boolean NOT NULL,
    roundabout boolean NOT NULL,
    level smallint NOT NULL,
    length_m double precision NOT NULL CHECK (length_m > 0),
    routable boolean NOT NULL,
    path geometry(LineString, 4326) NOT NULL CHECK (ST_IsValid(path)),
    PRIMARY KEY (network_id, id),
    FOREIGN KEY (network_id, start_id) REFERENCES network.junctions
        DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (network_id, end_id) REFERENCES network.junctions
        DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX segments_path_idx ON network.segments USING gist (path);
CREATE INDEX segments_start_idx ON network.segments (network_id, start_id);
CREATE INDEX segments_end_idx ON network.segments (network_id, end_id);
COMMENT ON TABLE network.segments
    IS 'Roads between two junctions. Traffic on one-way roads runs from start to end';
COMMENT ON COLUMN network.segments.lanes IS 'Lanes of both directions together';
COMMENT ON COLUMN network.segments.speed_kmh
    IS 'Mapped speed limit, or an assumption by road class that is not a legal limit';
"""


def upgrade() -> None:
    op.execute(STATEMENTS)


def downgrade() -> None:
    op.execute("DROP SCHEMA network CASCADE")
