from fastapi import APIRouter

from app.api.v1 import (
    alerts,
    analytics,
    city,
    digital_twin,
    forecasts,
    health,
    live_data,
    network,
    routes,
    signals,
    simulation,
)

router = APIRouter(prefix="/api/v1")
router.include_router(health.router)
router.include_router(city.router)
router.include_router(live_data.router)
router.include_router(analytics.router)
router.include_router(forecasts.router)
router.include_router(network.router)
router.include_router(routes.router)
router.include_router(simulation.router)
router.include_router(digital_twin.router)
router.include_router(signals.router)
router.include_router(alerts.router)
