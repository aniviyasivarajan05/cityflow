from fastapi import APIRouter

from app import __version__
from app.api.dependencies import SettingsDep
from app.schemas.app_info import AppInfo

router = APIRouter(tags=["application"])


@router.get("/")
async def read_app_info(settings: SettingsDep) -> AppInfo:
    return AppInfo(
        name=settings.app_name,
        version=__version__,
        environment=settings.app_env,
    )
