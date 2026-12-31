from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.dependencies import DatabaseDep, SettingsDep
from app.schemas.alerts import (
    AlertDetails,
    AlertList,
    AlertPoints,
    AlertsInfo,
    Kind,
    Severity,
    Source,
    Status,
    StatusRequest,
)
from app.schemas.error import ErrorResponse
from app.services import alerts
from app.services.alerts import Filters, StatusConflictError, UnknownAlertError

# Nothing is cached, because a status can change at any time.
router = APIRouter(
    prefix="/alerts",
    tags=["unusual traffic"],
    responses={
        422: {"model": ErrorResponse, "description": "A parameter is not valid"},
        503: {
            "model": ErrorResponse,
            "description": "The database is unavailable or holds no alerts",
        },
    },
)
UNKNOWN = {404: {"model": ErrorResponse, "description": "The alert is unknown"}}

SourceQuery = Annotated[
    Source, Query(description="Readings of 2017 or simulated days. Never mixed")
]


def read_filters(
    source: SourceQuery,
    kind: Annotated[list[Kind] | None, Query(description="One or more kinds")] = None,
    severity: Annotated[list[Severity] | None, Query()] = None,
    status: Annotated[list[Status] | None, Query()] = None,
    start_date: Annotated[
        date | None, Query(description="First local date. Historical replay only")
    ] = None,
    end_date: Annotated[
        date | None, Query(description="Last local date. Historical replay only")
    ] = None,
    simulated_day: Annotated[
        int | None, Query(ge=0, le=1_000_000, description="Simulated traffic only")
    ] = None,
) -> Filters:
    if source == "simulated" and (start_date or end_date):
        raise HTTPException(422, "Simulated days have no date. Use simulated_day")
    if source == "historical_replay" and simulated_day is not None:
        raise HTTPException(422, "The historical replay has no simulated days")
    if start_date and end_date and start_date > end_date:
        raise HTTPException(422, "The first date must not be after the last date")
    return Filters(kind, severity, status, start_date, end_date, simulated_day)


FiltersDep = Annotated[Filters, Depends(read_filters)]


def report_unknown(number: UUID) -> HTTPException:
    return HTTPException(404, f"There is no alert {number}")


@router.get("/info")
async def read_info(database: DatabaseDep) -> AlertsInfo:
    """Both sources with their method, evaluation and numbers of alerts.

    An alert shows unusual traffic. The cause is unknown.
    """
    return await alerts.read_info(database)


@router.get("")
async def list_alerts(
    database: DatabaseDep,
    source: SourceQuery,
    filters: FiltersDep,
    sort: Annotated[
        Literal["time", "severity"], Query(description="Newest or most severe first")
    ] = "time",
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> AlertList:
    """One page of the alerts that match all filters."""
    return await alerts.list_alerts(database, source, filters, sort, limit, offset)


@router.get("/points")
async def list_points(
    database: DatabaseDep, source: SourceQuery, filters: FiltersDep
) -> AlertPoints:
    """Places of all alerts that match the filters, for a map."""
    return await alerts.list_points(database, source, filters)


@router.get("/{number}", responses=UNKNOWN)
async def read_alert(
    settings: SettingsDep, database: DatabaseDep, number: UUID
) -> AlertDetails:
    """Reason, affected places, actual and normal speeds, and the history of the status."""
    try:
        return await alerts.read_alert(database, settings, number)
    except UnknownAlertError:
        raise report_unknown(number) from None


@router.post(
    "/{number}/status",
    responses=UNKNOWN
    | {
        409: {
            "model": ErrorResponse,
            "description": "The alert has this status already, or another one than expected",
        }
    },
)
async def change_status(
    settings: SettingsDep, database: DatabaseDep, number: UUID, request: StatusRequest
) -> AlertDetails:
    """Change the status, with an optional note.

    There are no user accounts, so the history does not say who made a change.
    """
    try:
        return await alerts.change_status(database, settings, number, request)
    except UnknownAlertError:
        raise report_unknown(number) from None
    except StatusConflictError as exc:
        raise HTTPException(409, str(exc)) from None
