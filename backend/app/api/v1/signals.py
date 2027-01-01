from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from app.api.dependencies import DatabaseDep, SettingsDep
from app.schemas.error import ErrorResponse
from app.schemas.signals import Scope, SignalComparison, SignalOverview
from app.services import signals
from app.services.signals import UnknownCaseError

router = APIRouter(
    prefix="/signals",
    tags=["signal comparison"],
    responses={
        422: {"model": ErrorResponse, "description": "A parameter is not valid"},
        503: {
            "model": ErrorResponse,
            "description": "The database is unavailable or holds no comparison of signals",
        },
    },
)


@router.get("/overview")
async def read_overview(settings: SettingsDep, database: DatabaseDep) -> SignalOverview:
    """Signals of the study area, compared junctions, rules and cases.

    The real timings are unknown. The results are simulated and must not be used to set
    real signals.
    """
    return await signals.read_overview(database, settings)


@router.get("/comparison")
async def read_comparison(
    settings: SettingsDep,
    database: DatabaseDep,
    case: Annotated[
        str,
        Query(
            pattern=r"^[a-z_]{1,40}$",
            description="Demand and time, as listed in the overview",
            examples=["evening"],
        ),
    ],
    scope: Annotated[
        Scope,
        Query(description="Plans at mapped signals, or signals added at other junctions"),
    ],
) -> SignalComparison:
    """Stored results of each plan at its junctions and in the whole study area."""
    try:
        return await signals.read_comparison(database, settings, case, scope)
    except UnknownCaseError as exc:
        raise HTTPException(422, str(exc)) from None
