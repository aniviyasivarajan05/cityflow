from typing import Annotated

import asyncpg
import httpx2
from fastapi import Depends, Request

from app.core.config import Settings


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_http_client(request: Request) -> httpx2.AsyncClient:
    return request.app.state.http_client


def get_database(request: Request) -> asyncpg.Pool:
    return request.app.state.database


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
HttpClientDep = Annotated[httpx2.AsyncClient, Depends(get_http_client)]
DatabaseDep = Annotated[asyncpg.Pool, Depends(get_database)]
