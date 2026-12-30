from fastapi import APIRouter, Response, status

from app.api.dependencies import SettingsDep
from app.database.readiness import check_readiness
from app.schemas.health import Health, Readiness

router = APIRouter(prefix="/health", tags=["health"])


@router.get("")
async def read_health() -> Health:
    return Health()


@router.get(
    "/ready",
    responses={
        503: {"model": Readiness, "description": "At least one service is down"}
    },
)
async def read_readiness(settings: SettingsDep, response: Response) -> Readiness:
    readiness = await check_readiness(settings)
    if readiness.status != "ready":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return readiness
