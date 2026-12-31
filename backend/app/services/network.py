"""Reads the road network from PostGIS. The data pipeline imports it."""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

import asyncpg

from app.core.config import Settings
from app.schemas.network import (
    Bounds,
    Coordinates,
    ImportantJunction,
    ImportantJunctions,
    LineString,
    NetworkSummary,
    Road,
    RoadSearch,
    SegmentDetails,
    SegmentEnd,
    SourcedBool,
    SourcedNumber,
)
from app.services.analytics import open_connection
from app.services.errors import ServiceUnavailableError

NOT_LOADED = "The road network has not been loaded"
OSM_WAY_URL = "https://www.openstreetmap.org/way/{}"

TILE_LAYER = "roads"
# Below this zoom level, small roads are too dense to be told apart.
ALL_ROADS_FROM_ZOOM = 12
SMALL_ROADS = ["local", "service"]

NETWORK_QUERY = """
SELECT *, ST_Y(centre) AS latitude, ST_X(centre) AS longitude,
    extract(epoch FROM loaded_at)::bigint AS loaded_seconds
FROM network.networks WHERE city = $1
"""
SEGMENT_QUERY = """
SELECT s.*, ST_AsGeoJSON(s.path) AS geometry,
    a.kind AS start_kind, a.name AS start_name, a.roads AS start_roads,
    ST_Y(a.location) AS start_latitude, ST_X(a.location) AS start_longitude,
    b.kind AS end_kind, b.name AS end_name, b.roads AS end_roads,
    ST_Y(b.location) AS end_latitude, ST_X(b.location) AS end_longitude
FROM network.segments s
JOIN network.junctions a ON a.network_id = s.network_id AND a.id = s.start_id
JOIN network.junctions b ON b.network_id = s.network_id AND b.id = s.end_id
WHERE s.network_id = $1 AND s.id = $2
"""
# Lanes that the simulation of the city centre corrects, for the same roads only
CORRECTION_QUERY = """
SELECT (item ->> 'corrected')::integer
FROM simulation.runs r
JOIN network.networks n ON n.id = r.network_id AND n.sha256 = r.network_sha256,
    jsonb_array_elements(r.results #> '{network,adjusted,lanes}') item
WHERE n.id = $1 AND (item ->> 'osm_way_id')::bigint = $2
"""
JUNCTIONS_QUERY = """
SELECT *, ST_Y(location) AS latitude, ST_X(location) AS longitude
FROM network.junctions
WHERE network_id = $1 AND importance_rank <= $2
ORDER BY importance_rank
"""
# A road matches by any of its names or its number. Names that start with the text and
# long roads come first.
ROADS_QUERY = """
SELECT name, array_remove(array_agg(DISTINCT ref), NULL) AS refs,
    count(*) AS segments, sum(length_m) / 1000 AS length_km,
    mode() WITHIN GROUP (ORDER BY road_group) AS road_group,
    (array_agg(id ORDER BY length_m DESC, id))[1] AS longest_segment_id,
    ST_Extent(path)::geometry AS extent,
    min(strpos(search_text, $2)) AS position
FROM network.segments
WHERE network_id = $1 AND name IS NOT NULL AND strpos(search_text, $2) > 0
GROUP BY name
"""
SEARCH_QUERY = f"""
SELECT r.*, ST_XMin(extent) AS west, ST_YMin(extent) AS south,
    ST_XMax(extent) AS east, ST_YMax(extent) AS north,
    ST_X(middle) AS longitude, ST_Y(middle) AS latitude
FROM ({ROADS_QUERY}) r
JOIN network.segments s ON s.network_id = $1 AND s.id = r.longest_segment_id,
    ST_LineInterpolatePoint(s.path, 0.5) AS middle
ORDER BY position > 1, r.length_km DESC, r.name
LIMIT $3
"""
TILE_QUERY = """
WITH bounds AS (
    SELECT ST_TileEnvelope($2, $3, $4) AS tile,
        ST_Transform(ST_TileEnvelope($2, $3, $4, margin => 64.0 / 4096), 4326) AS area
), roads AS (
    SELECT s.id, s.road_group, s.road_class, s.name, s.oneway, s.speed_assumed, s.routable,
        ST_AsMVTGeom(ST_Transform(s.path, 3857), bounds.tile, 4096, 64, true) AS geom
    FROM network.segments s, bounds
    WHERE s.network_id = $1 AND s.path && bounds.area AND s.road_group <> ALL($5)
)
SELECT ST_AsMVT(roads, $6, 4096, 'geom') FROM roads WHERE geom IS NOT NULL
"""


class SegmentNotFoundError(Exception):
    pass


@dataclass(frozen=True)
class Network:
    id: int
    row: asyncpg.Record


@asynccontextmanager
async def open_network(
    pool: asyncpg.Pool, city: str
) -> AsyncIterator[tuple[asyncpg.Connection, Network]]:
    async with open_connection(pool, "Roads") as connection:
        try:
            row = await connection.fetchrow(NETWORK_QUERY, city)
        except (asyncpg.UndefinedTableError, asyncpg.InvalidSchemaNameError):
            row = None
        if row is None:
            raise ServiceUnavailableError(NOT_LOADED)
        yield connection, Network(row["id"], row)


def simplify_text(text: str) -> str:
    """Ignore case, spaces and punctuation, as the pipeline does for road names."""
    return "".join(character for character in text.casefold() if character.isalnum())


async def read_summary(pool: asyncpg.Pool, settings: Settings) -> NetworkSummary:
    async with open_network(pool, settings.city_name) as (_, network):
        row = network.row
    results = json.loads(row["results"])
    return NetworkSummary(
        city=row["city"],
        centre=Coordinates(latitude=row["latitude"], longitude=row["longitude"]),
        radius_km=row["radius_km"],
        source=json.loads(row["source"]),
        data_date=row["data_date"],
        version=f"{row['sha256'][:12]}-{row['loaded_seconds']}",
        importance_spacing_m=results["importance"]["spacing_m"],
        **{
            name: value
            for name, value in results.items()
            if name in NetworkSummary.model_fields
        },
    )


def read_end(row: asyncpg.Record, end: str) -> SegmentEnd:
    return SegmentEnd(
        id=row[f"{end}_id"],
        kind=row[f"{end}_kind"],
        name=row[f"{end}_name"],
        roads=json.loads(row[f"{end}_roads"]),
        latitude=row[f"{end}_latitude"],
        longitude=row[f"{end}_longitude"],
    )


async def find_corrected_lanes(
    connection: asyncpg.Connection, network_id: int, way: int
) -> int | None:
    try:
        return await connection.fetchval(CORRECTION_QUERY, network_id, way)
    except (asyncpg.UndefinedTableError, asyncpg.InvalidSchemaNameError):
        return None


async def read_segment(
    pool: asyncpg.Pool, settings: Settings, segment_id: int
) -> SegmentDetails:
    async with open_network(pool, settings.city_name) as (connection, network):
        row = await connection.fetchrow(SEGMENT_QUERY, network.id, segment_id)
        if row is None:
            raise SegmentNotFoundError(segment_id)
        corrected = await find_corrected_lanes(connection, network.id, row["osm_way_id"])

    def get_source(name: str) -> str:
        return "assumed" if row[f"{name}_assumed"] else "mapped"

    copied = ("name", "ref", "road_class", "road_group", "tunnel", "roundabout", "routable")
    speed = round(row["speed_kmh"], 1)
    return SegmentDetails(
        id=row["id"],
        osm_way_id=row["osm_way_id"],
        osm_url=OSM_WAY_URL.format(row["osm_way_id"]),
        oneway=SourcedBool(value=row["oneway"], source=get_source("oneway")),
        lanes=(
            SourcedNumber(value=row["lanes"], source=get_source("lanes"))
            if corrected is None
            else SourcedNumber(value=corrected, source="corrected")
        ),
        mapped_lanes=None if corrected is None else row["lanes"],
        speed_kmh=SourcedNumber(value=speed, source=get_source("speed")),
        bridge=SourcedBool(value=row["bridge"], source=get_source("bridge")),
        length_m=row["length_m"],
        free_flow_seconds=round(row["length_m"] / (row["speed_kmh"] / 3.6), 2),
        start=read_end(row, "start"),
        end=read_end(row, "end"),
        geometry=LineString.model_validate_json(row["geometry"]),
        **{name: row[name] for name in copied},
    )


async def read_junctions(
    pool: asyncpg.Pool, settings: Settings, limit: int
) -> ImportantJunctions:
    async with open_network(pool, settings.city_name) as (connection, network):
        rows = await connection.fetch(JUNCTIONS_QUERY, network.id, limit)
    return ImportantJunctions(
        places=json.loads(network.row["results"])["importance"]["places"],
        junctions=[
            ImportantJunction(
                rank=row["importance_rank"],
                id=row["id"],
                name=row["name"],
                roads=json.loads(row["roads"]),
                degree=row["degree"],
                route_share=round(row["betweenness"], 6),
                latitude=row["latitude"],
                longitude=row["longitude"],
            )
            for row in rows
        ],
    )


async def search_roads(
    pool: asyncpg.Pool, settings: Settings, query: str, limit: int
) -> RoadSearch:
    text = simplify_text(query)
    async with open_network(pool, settings.city_name) as (connection, network):
        # Punctuation alone would match every road.
        rows = await connection.fetch(SEARCH_QUERY, network.id, text, limit) if text else []
    copied = (
        "name",
        "refs",
        "road_group",
        "segments",
        "length_km",
        "longest_segment_id",
    )

    def get_bounds(row: asyncpg.Record) -> Bounds:
        return Bounds(**{side: row[side] for side in ("west", "south", "east", "north")})

    return RoadSearch(
        query=query,
        roads=[
            Road(
                bounds=get_bounds(row),
                middle=Coordinates(latitude=row["latitude"], longitude=row["longitude"]),
                **{name: row[name] for name in copied},
            )
            for row in rows
        ],
    )


async def read_tile(
    pool: asyncpg.Pool, settings: Settings, z: int, x: int, y: int
) -> bytes:
    """Return a Mapbox vector tile, which is empty outside the network."""
    hidden: list[Any] = [] if z >= ALL_ROADS_FROM_ZOOM else SMALL_ROADS
    async with open_network(pool, settings.city_name) as (connection, network):
        return await connection.fetchval(
            TILE_QUERY, network.id, z, x, y, hidden, TILE_LAYER
        )
