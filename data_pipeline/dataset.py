"""Facts about the PEMS-BAY dataset that the other modules rely on."""

from dataclasses import dataclass


@dataclass(frozen=True)
class SourceFile:
    name: str
    md5: str

    @property
    def url(self) -> str:
        return f"{RECORD_URL}/files/{self.name}?download=1"


RECORD_URL = "https://zenodo.org/records/5146275"
DOI = "10.5281/zenodo.5146275"
SLUG = "pems-bay"
TITLE = "PEMS-BAY"
REGION = "San Francisco Bay Area, California, United States"
LICENCE = "CC BY 4.0"
LICENCE_URL = "https://creativecommons.org/licenses/by/4.0/"
LABEL = "historical"

SPEEDS = SourceFile("PEMS-BAY.csv", "c8dea58987a5882e946217c22fdb8256")
SENSORS = SourceFile("PEMS-BAY-META.csv", "6427ca7d8b37140535886dd66d6f0211")
CONNECTIONS = SourceFile("adj_mx_bay.pkl", "55d25daceac847312b7748c59ded6f77")
FILES = (SPEEDS, SENSORS, CONNECTIONS)

TIMEZONE = "America/Los_Angeles"
INTERVAL_MINUTES = 5
READINGS_PER_HOUR = 60 // INTERVAL_MINUTES
READINGS_PER_DAY = 24 * READINGS_PER_HOUR
EXPECTED_SENSORS = 325
EXPECTED_READINGS = 52_116

KMH_PER_MPH = 1.609344
