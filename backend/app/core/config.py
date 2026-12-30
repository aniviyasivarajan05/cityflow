from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "CityFlow"
    app_env: Literal["development", "staging", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    # NoDecode turns off JSON parsing so the variable can be a comma-separated list.
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:3000"]

    city_name: str = "Thrissur"
    city_state: str = "Kerala"
    city_country: str = "India"
    city_latitude: float = Field(default=10.5276, ge=-90, le=90)
    city_longitude: float = Field(default=76.2144, ge=-180, le=180)

    postgres_host: str = "127.0.0.1"
    postgres_port: int = Field(default=5433, ge=1, le=65535)
    postgres_db: str = "cityflow"
    postgres_user: str = "cityflow"
    postgres_password: SecretStr = SecretStr("")

    redis_host: str = "127.0.0.1"
    redis_port: int = Field(default=6379, ge=1, le=65535)

    readiness_timeout_seconds: float = Field(default=2.0, gt=0, le=30)

    @field_validator("cors_origins", mode="before")
    @classmethod
    def split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
