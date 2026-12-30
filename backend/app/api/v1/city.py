from fastapi import APIRouter

from app.api.dependencies import SettingsDep
from app.schemas.city import City

router = APIRouter(prefix="/city", tags=["city"])


@router.get("")
async def read_city(settings: SettingsDep) -> City:
    return City(
        name=settings.city_name,
        state=settings.city_state,
        country=settings.city_country,
        latitude=settings.city_latitude,
        longitude=settings.city_longitude,
        timezone=settings.city_timezone,
    )
