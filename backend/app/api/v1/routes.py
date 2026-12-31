from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query

from app.api.dependencies import RoutePlannerDep
from app.routing.weights import Objective
from app.schemas.error import ErrorResponse
from app.schemas.routes import RoutePlan, RoutingInfo
from app.services.route_planner import (
    NoRouteError,
    Place,
    RouteRequest,
    RouteRequestError,
)

MOST_CLOSURES = 20

router = APIRouter(
    prefix="/routes",
    tags=["routes"],
    responses={
        503: {
            "model": ErrorResponse,
            "description": "The road network is unavailable or the search took too long",
        }
    },
)

Latitude = Annotated[float, Query(ge=-90, le=90, allow_inf_nan=False)]
Longitude = Annotated[float, Query(ge=-180, le=180, allow_inf_nan=False)]


@router.get(
    "",
    responses={
        404: {"model": ErrorResponse, "description": "There is no legal route"},
        422: {
            "model": ErrorResponse,
            "description": "A parameter is not valid, or a place is outside the area or "
            "too far from a road",
        },
    },
)
async def plan_route(
    planner: RoutePlannerDep,
    start_latitude: Latitude,
    start_longitude: Longitude,
    destination_latitude: Latitude,
    destination_longitude: Longitude,
    objective: Objective = "fastest",
    alternatives: Annotated[
        int, Query(ge=0, le=2, description="Most routes besides the best one")
    ] = 2,
    closed: Annotated[
        list[int] | None,
        Query(
            max_length=MOST_CLOSURES,
            description="Road segments that are closed for this request only",
        ),
    ] = None,
    algorithm: Annotated[
        Literal["a_star", "dijkstra"],
        Query(description="Both find routes of the same cost. A* examines fewer roads"),
    ] = "a_star",
) -> RoutePlan:
    """Routes by car between two places. Times are estimates without live traffic."""
    request = RouteRequest(
        start=Place(start_latitude, start_longitude),
        destination=Place(destination_latitude, destination_longitude),
        objective=objective,
        alternatives=alternatives,
        closed=tuple(dict.fromkeys(closed or [])),
        estimate=algorithm == "a_star",
    )
    try:
        return await planner.plan(request)
    except RouteRequestError as exc:
        raise HTTPException(422, str(exc)) from None
    except NoRouteError as exc:
        raise HTTPException(404, str(exc)) from None


@router.get("/info")
async def read_info(planner: RoutePlannerDep) -> RoutingInfo:
    """The network in memory and the assumptions behind the estimates."""
    return await planner.describe()
