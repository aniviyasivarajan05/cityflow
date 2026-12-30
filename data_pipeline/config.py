from dataclasses import dataclass
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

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
    def validation(self) -> Path:
        return self.processed / "validation.json"

    @property
    def report_json(self) -> Path:
        return self.processed / "quality-report.json"

    @property
    def report_markdown(self) -> Path:
        return self.processed / "quality-report.md"
