import gzip
from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, Request, Response
from pydantic import BaseModel

from app.api.dependencies import DatabaseDep, SettingsDep
from app.core.config import Settings
from app.schemas.error import ErrorResponse
from app.schemas.network import (
    ImportantJunctions,
    NetworkSummary,
    RoadSearch,
    SegmentDetails,
)
from app.services import network
from app.services.cache import get_or_load
from app.services.network import SegmentNotFoundError

# Part of every cache key. Raise it when a response changes, so old entries are ignored.
CACHE_VERSION = 1
TILE_TYPE = "application/vnd.mapbox-vector-tile"
GREATEST_ZOOM = 16
LARGEST_ID = 2**63 - 1

router = APIRouter(
    prefix="/network",
    tags=["road network"],
    responses={
        422: {"model": ErrorResponse, "description": "A parameter is not valid"},
        503: {
            "model": ErrorResponse,
            "description": "The database is unavailable or holds no road network",
        },
    },
)


async def get_cached[T: BaseModel](
    settings: Settings, name: str, model: type[T], load: Callable[[], Awaitable[T]]
) -> T:
    key = f"cityflow:network:{CACHE_VERSION}:{settings.city_name}:{name}"
    seconds = settings.analytics_cache_seconds
    return await get_or_load(settings, key, seconds, model, load)


@router.get("/summary")
async def read_summary(settings: SettingsDep, database: DatabaseDep) -> NetworkSummary:
    """Size, road classes, mapped shares, excluded parts and source of the network."""
    return await get_cached(
        settings,
        "summary",
        NetworkSummary,
        lambda: network.read_summary(database, settings),
    )


@router.get("/roads")
async def search_roads(
    settings: SettingsDep,
    database: DatabaseDep,
    query: Annotated[
        str,
        Query(min_length=2, max_length=80, description="Part of a road name or number"),
    ],
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> RoadSearch:
    """Named roads that match. Case, spaces and punctuation are ignored."""
    return await network.search_roads(database, settings, query, limit)


@router.get(
    "/segments/{segment_id}",
    responses={404: {"model": ErrorResponse, "description": "Unknown segment"}},
)
async def read_segment(
    settings: SettingsDep,
    database: DatabaseDep,
    segment_id: Annotated[int, Path(ge=1, le=LARGEST_ID)],
) -> SegmentDetails:
    """One road segment. Every value says whether it is mapped or assumed."""
    try:
        return await network.read_segment(database, settings, segment_id)
    except SegmentNotFoundError:
        raise HTTPException(404, f"There is no road segment {segment_id}") from None


@router.get("/junctions")
async def read_junctions(
    settings: SettingsDep,
    database: DatabaseDep,
    limit: Annotated[int, Query(ge=1, le=20)] = 10,
) -> ImportantJunctions:
    """Junctions on the largest share of fastest routes. Not a measure of traffic."""
    return await get_cached(
        settings,
        f"junctions:{limit}",
        ImportantJunctions,
        lambda: network.read_junctions(database, settings, limit),
    )


@router.get(
    "/tiles/{z}/{x}/{y}.mvt",
    response_class=Response,
    responses={200: {"content": {TILE_TYPE: {}}, "description": "Mapbox vector tile"}},
)
async def read_tile(
    request: Request,
    settings: SettingsDep,
    database: DatabaseDep,
    z: Annotated[int, Path(ge=0, le=GREATEST_ZOOM)],
    x: Annotated[int, Path(ge=0)],
    y: Annotated[int, Path(ge=0)],
) -> Response:
    """Roads for a map, in the layer `roads`. Small roads are included from zoom 12."""
    if max(x, y) >= 2**z:
        raise HTTPException(422, f"There is no tile {x}/{y} at zoom {z}")
    tile = await network.read_tile(database, settings, z, x, y)
    # Browsers keep tiles. Clients add the version of the summary to get new ones.
    headers = {
        "Cache-Control": f"public, max-age={settings.analytics_cache_seconds}",
        "Vary": "Accept-Encoding",
    }
    if "gzip" in request.headers.get("Accept-Encoding", ""):
        tile = gzip.compress(tile, compresslevel=5)
        headers["Content-Encoding"] = "gzip"
    return Response(tile, media_type=TILE_TYPE, headers=headers)
