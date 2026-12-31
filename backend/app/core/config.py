from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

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
    city_timezone: str = "Asia/Kolkata"

    postgres_host: str = "127.0.0.1"
    postgres_port: int = Field(default=5433, ge=1, le=65535)
    postgres_db: str = "cityflow"
    postgres_user: str = "cityflow"
    postgres_password: SecretStr = SecretStr("")

    redis_host: str = "127.0.0.1"
    redis_port: int = Field(default=6379, ge=1, le=65535)

    readiness_timeout_seconds: float = Field(default=2.0, gt=0, le=30)

    open_meteo_weather_base_url: str = "https://api.open-meteo.com"
    open_meteo_air_quality_base_url: str = "https://air-quality-api.open-meteo.com"
    open_meteo_timeout_seconds: float = Field(default=5.0, gt=0, le=30)
    live_data_cache_seconds: int = Field(default=900, ge=1)

    analytics_cache_seconds: int = Field(default=3600, ge=1)
    analytics_timeout_seconds: float = Field(default=5.0, gt=0, le=30)

    network_drive_on_left: bool = True
    routing_snap_limit_m: float = Field(default=250, gt=0, le=2000)
    routing_timeout_seconds: float = Field(default=5.0, gt=0, le=30)

    @field_validator("city_timezone")
    @classmethod
    def check_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (KeyError, ValueError, OSError) as exc:
            raise ValueError(f"Unknown IANA time zone: {value!r}") from exc
        return value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
