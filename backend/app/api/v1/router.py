from fastapi import APIRouter

from app.api.v1 import analytics, city, forecasts, health, live_data

router = APIRouter(prefix="/api/v1")
router.include_router(health.router)
router.include_router(city.router)
router.include_router(live_data.router)
router.include_router(analytics.router)
router.include_router(forecasts.router)
