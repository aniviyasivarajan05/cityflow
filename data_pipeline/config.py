from dataclasses import dataclass
from pathlib import Path

from pydantic import Field, SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from data_pipeline.dataset import READINGS_PER_HOUR
from data_pipeline.errors import PipelineError
from data_pipeline.levels import CONGESTED_RATIO

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class DatabaseSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5433
    postgres_db: str = "cityflow"
    postgres_user: str = "cityflow"
    postgres_password: SecretStr = SecretStr("")


class RuleSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        env_prefix="PIPELINE_",
        extra="ignore",
    )

    flat_limit_hours: float = Field(1, ge=0.25, le=24)
    night_start_hour: int = Field(22, ge=0, le=23)
    night_end_hour: int = Field(7, ge=0, le=23)
    input_readings: int = Field(12, ge=1)
    horizon_readings: int = Field(12, ge=1)
    free_flow_percentile: float = Field(85, ge=50, le=100)
    free_flow_min_nights: int = Field(12, ge=1)


class NetworkSettings(BaseSettings):
    """The area of the road network and the service that supplies it."""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    city_name: str = "Thrissur"
    city_latitude: float = Field(10.5276, ge=-85, le=85)
    city_longitude: float = Field(76.2144, ge=-180, le=180)
    # Overpass is a shared public service, so the size of one request is limited.
    network_radius_km: float = Field(8, ge=0.5, le=25)
    # Decides the direction in which roundabouts are expected to run.
    network_drive_on_left: bool = True
    overpass_url: str = "https://overpass-api.de/api/interpreter"
    overpass_timeout_seconds: int = Field(120, ge=10, le=600)


@dataclass(frozen=True)
class Rules:
    """The adjustable limits. docs/data-pipeline.md gives the reasons for the defaults."""

    flat_limit_hours: float = 1
    night_start_hour: int = 22
    night_end_hour: int = 7
    input_readings: int = 12
    horizon_readings: int = 12
    # Shared with every other part of CityFlow, so it is not a setting of its own.
    congestion_ratio: float = CONGESTED_RATIO
    free_flow_percentile: float = 85
    free_flow_min_nights: int = 12

    @property
    def flat_limit_readings(self) -> int:
        return round(self.flat_limit_hours * READINGS_PER_HOUR)


def read_settings[T: BaseSettings](model: type[T]) -> T:
    """Read settings from .env and name the variable of every invalid value."""
    prefix = model.model_config.get("env_prefix", "")
    try:
        return model()
    except ValidationError as exc:
        problems = "; ".join(
            f"{prefix}{'_'.join(map(str, error['loc'])).upper()}: {error['msg']}"
            for error in exc.errors()
        )
        raise PipelineError(f"The settings are not valid. {problems}") from exc


def read_rules() -> Rules:
    return Rules(**read_settings(RuleSettings).model_dump())


@dataclass(frozen=True)
class Paths:
    """Locations of the pipeline's files, all below one data folder."""

    data: Path = PROJECT_ROOT / "data"

    @property
    def raw(self) -> Path:
        return self.data / "raw" / "pems-bay"

    @property
    def processed(self) -> Path:
        return self.data / "processed" / "pems-bay"

    @property
    def readings(self) -> Path:
        return self.processed / "readings"

    @property
    def sensors(self) -> Path:
        return self.processed / "sensors.parquet"

    @property
    def connections(self) -> Path:
        return self.processed / "connections.parquet"

    @property
    def splits(self) -> Path:
        return self.processed / "splits.json"

    @property
    def cleaning(self) -> Path:
        return self.processed / "cleaning.json"

    @property
    def copied_days(self) -> Path:
        return self.processed / "copied-days.csv"

    @property
    def partial_copies(self) -> Path:
        return self.processed / "partial-copies.csv"

    @property
    def shared_days(self) -> Path:
        return self.processed / "shared-days.csv"

    @property
    def analysis(self) -> Path:
        return self.processed / "analysis"

    @property
    def analysis_results(self) -> Path:
        return self.analysis / "results.json"

    @property
    def validation(self) -> Path:
        return self.processed / "validation.json"

    @property
    def report_json(self) -> Path:
        return self.processed / "quality-report.json"

    @property
    def report_markdown(self) -> Path:
        return self.processed / "quality-report.md"


@dataclass(frozen=True)
class NetworkPaths:
    """Locations of the road network files, all below one data folder."""

    data: Path = PROJECT_ROOT / "data"

    @property
    def raw(self) -> Path:
        return self.data / "raw" / "openstreetmap"

    @property
    def extract(self) -> Path:
        return self.raw / "roads.json"

    @property
    def extract_details(self) -> Path:
        """Date, checksum and query of the extract."""
        return self.raw / "extract.json"

    @property
    def processed(self) -> Path:
        return self.data / "processed" / "road-network"

    @property
    def junctions(self) -> Path:
        return self.processed / "junctions.parquet"

    @property
    def segments(self) -> Path:
        return self.processed / "segments.parquet"

    @property
    def road_points(self) -> Path:
        """Gates and traffic signals."""
        return self.processed / "road-points.parquet"

    @property
    def turn_restrictions(self) -> Path:
        return self.processed / "turn-restrictions.parquet"

    @property
    def results(self) -> Path:
        return self.processed / "results.json"

    @property
    def report(self) -> Path:
        return self.processed / "network-report.md"
