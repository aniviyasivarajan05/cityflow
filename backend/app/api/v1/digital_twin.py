from uuid import UUID

from fastapi import APIRouter, HTTPException, Response

from app.api.dependencies import DatabaseDep, SettingsDep
from app.schemas.digital_twin import (
    CreatedScenario,
    ScenarioDetails,
    ScenarioList,
    ScenarioRequest,
    ScenarioSummary,
    TwinInfo,
    TwinRoads,
)
from app.schemas.error import ErrorResponse
from app.services import digital_twin
from app.services.digital_twin import (
    InvalidScenarioError,
    NotCancellableError,
    QueueFullError,
    UnknownScenarioError,
)

router = APIRouter(
    prefix="/digital-twin",
    tags=["digital twin"],
    responses={
        503: {
            "model": ErrorResponse,
            "description": "The database or the queue is unavailable, or nothing was set up",
        },
    },
)
UNKNOWN = {404: {"model": ErrorResponse, "description": "The scenario is unknown"}}


def report_unknown(number: UUID) -> HTTPException:
    return HTTPException(404, f"There is no scenario {number}")


@router.get("/info")
async def read_info(settings: SettingsDep, database: DatabaseDep) -> TwinInfo:
    """Demand levels, limits and expected computing times of scenarios.

    All traffic is simulated from assumptions and was not measured. The access of emergency
    vehicles is not modelled.
    """
    return await digital_twin.read_info(database, settings)


@router.get("/roads")
async def read_roads(settings: SettingsDep, database: DatabaseDep) -> TwinRoads:
    """Road segments that can be closed, with their directions."""
    return await digital_twin.read_roads(database, settings)


@router.get("/scenarios")
async def list_scenarios(settings: SettingsDep, database: DatabaseDep) -> ScenarioList:
    """The latest scenarios and whether the worker is running."""
    return await digital_twin.list_scenarios(database, settings)


@router.post(
    "/scenarios",
    status_code=201,
    responses={
        200: {"model": CreatedScenario, "description": "An identical scenario exists already"},
        409: {"model": ErrorResponse, "description": "Too many scenarios are waiting"},
        422: {"model": ErrorResponse, "description": "The scenario breaks a rule"},
    },
)
async def create_scenario(
    settings: SettingsDep, database: DatabaseDep, request: ScenarioRequest, response: Response
) -> CreatedScenario:
    """Check a scenario and add it to the queue. The simulation runs in a separate worker."""
    try:
        created = await digital_twin.create_scenario(database, settings, request)
    except InvalidScenarioError as exc:
        raise HTTPException(422, str(exc)) from None
    except QueueFullError as exc:
        raise HTTPException(409, str(exc)) from None
    if created.reused:
        response.status_code = 200
    return created


@router.get("/scenarios/{number}", responses=UNKNOWN)
async def read_scenario(
    settings: SettingsDep, database: DatabaseDep, number: UUID
) -> ScenarioDetails:
    """State, progress and, once finished, the comparison with the same traffic."""
    try:
        return await digital_twin.read_scenario(database, settings, number)
    except UnknownScenarioError:
        raise report_unknown(number) from None


@router.post(
    "/scenarios/{number}/cancel",
    responses=UNKNOWN
    | {409: {"model": ErrorResponse, "description": "The scenario has already ended"}},
)
async def cancel_scenario(
    settings: SettingsDep, database: DatabaseDep, number: UUID
) -> ScenarioSummary:
    """Remove a waiting scenario, or ask the worker to stop a running one."""
    try:
        return await digital_twin.cancel_scenario(database, settings, number)
    except UnknownScenarioError:
        raise report_unknown(number) from None
    except NotCancellableError as exc:
        raise HTTPException(409, str(exc)) from None
