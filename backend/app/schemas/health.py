from typing import Literal

from pydantic import BaseModel


class Health(BaseModel):
    status: Literal["ok"] = "ok"


class ServiceStatus(BaseModel):
    status: Literal["up", "down"]
    detail: str | None = None


class ServiceReport(BaseModel):
    postgres: ServiceStatus
    redis: ServiceStatus


class Readiness(BaseModel):
    status: Literal["ready", "not_ready"]
    services: ServiceReport
