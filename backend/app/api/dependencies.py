from typing import Annotated

import asyncpg
import httpx2
from fastapi import Depends, Request

from app.core.config import Settings
from app.services.route_planner import RoutePlanner


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_http_client(request: Request) -> httpx2.AsyncClient:
    return request.app.state.http_client


def get_database(request: Request) -> asyncpg.Pool:
    return request.app.state.database


def get_route_planner(request: Request) -> RoutePlanner:
    return request.app.state.route_planner


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
HttpClientDep = Annotated[httpx2.AsyncClient, Depends(get_http_client)]
DatabaseDep = Annotated[asyncpg.Pool, Depends(get_database)]
RoutePlannerDep = Annotated[RoutePlanner, Depends(get_route_planner)]
