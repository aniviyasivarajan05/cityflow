"""Downloads the roads around the city centre from OpenStreetMap, once."""

import hashlib
import json
import logging
import os
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any

import httpx2

from data_pipeline.config import NetworkPaths, NetworkSettings
from data_pipeline.errors import PipelineError

logger = logging.getLogger(__name__)

ATTEMPTS = 3
FIRST_WAIT_SECONDS = 15
LONGEST_WAIT_SECONDS = 120
USER_AGENT = "CityFlow road network import/1.0 (one cached request per city)"

TITLE = "OpenStreetMap"
SOURCE_URL = "https://www.openstreetmap.org/copyright"
LICENCE = "ODbL 1.0"
LICENCE_URL = "https://opendatacommons.org/licenses/odbl/1-0/"
ATTRIBUTION = "© OpenStreetMap contributors"

# Roads for motor vehicles. Tracks, footpaths and roads under construction are left out.
MAIN_CLASSES = ("motorway", "trunk", "primary", "secondary", "tertiary")
ROAD_CLASSES = (
    *MAIN_CLASSES,
    *(f"{name}_link" for name in MAIN_CLASSES),
    "unclassified",
    "residential",
    "living_street",
    "service",
    "road",
)


class RetryableError(Exception):
    def __init__(self, message: str, wait_seconds: float | None = None) -> None:
        super().__init__(message)
        self.wait_seconds = wait_seconds


@dataclass(frozen=True)
class Extract:
    """Describes a saved extract."""

    query: str
    url: str
    # State of OpenStreetMap in the extract, as given by Overpass
    data_date: str
    downloaded_at: str
    sha256: str
    bytes: int


def build_query(settings: NetworkSettings) -> str:
    """Roads with any part inside the radius, their points and their turn restrictions."""
    metres = round(settings.network_radius_km * 1000)
    area = f"around:{metres},{settings.city_latitude},{settings.city_longitude}"
    return (
        f"[out:json][timeout:{settings.overpass_timeout_seconds}];"
        f'way["highway"~"^({"|".join(ROAD_CLASSES)})$"]({area})->.roads;'
        '(.roads;node(w.roads);rel(bw.roads)["type"="restriction"];);'
        "out body qt;"
    )


def fetch(client: httpx2.Client, url: str, query: str) -> bytes:
    try:
        response = client.post(url, data={"data": query})
    except httpx2.TransportError as exc:
        raise RetryableError(repr(exc)) from exc
    if response.status_code == 429 or response.status_code >= 500:
        wait = response.headers.get("Retry-After", "")
        raise RetryableError(
            f"HTTP {response.status_code}", float(wait) if wait.isdigit() else None
        )
    if response.status_code != 200:
        raise PipelineError(f"Overpass refused the request: HTTP {response.status_code}")
    return response.content


def read_data_date(content: bytes) -> str:
    """Return the date of the data. Raise if the answer is incomplete."""
    try:
        answer = json.loads(content)
        date = datetime.fromisoformat(answer["osm3s"]["timestamp_osm_base"])
        elements = answer["elements"]
    except (ValueError, KeyError, TypeError) as exc:
        raise RetryableError("The answer is not a valid extract") from exc
    # Overpass reports a timeout or lack of memory with status 200 and a remark.
    if "remark" in answer:
        raise RetryableError(f"Overpass stopped early: {answer['remark']}")
    if not any(element["type"] == "way" for element in elements):
        raise PipelineError("OpenStreetMap has no roads in this area. Check CITY_* in .env.")
    return date.astimezone(UTC).isoformat()


def read_extract_details(paths: NetworkPaths) -> Extract | None:
    """Return the details of the saved extract, or None if it is missing or changed."""
    try:
        details = Extract(**json.loads(paths.extract_details.read_text(encoding="utf-8")))
        with paths.extract.open("rb") as file:
            checksum = hashlib.file_digest(file, "sha256").hexdigest()
    except (OSError, ValueError, TypeError):
        return None
    return details if checksum == details.sha256 else None


def load_extract(paths: NetworkPaths) -> tuple[Extract, list[dict[str, Any]]]:
    details = read_extract_details(paths)
    if details is None:
        raise PipelineError(
            "There is no valid road extract. Run `network download` first."
        )
    content = json.loads(paths.extract.read_text(encoding="utf-8"))
    return details, content["elements"]


def download_extract(
    settings: NetworkSettings,
    paths: NetworkPaths,
    refresh: bool = False,
    client: httpx2.Client | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> Extract:
    """Return the saved extract for these settings, or request a new one."""
    query = build_query(settings)
    saved = read_extract_details(paths)
    if saved and saved.query == query and not refresh:
        logger.info("The extract of %s is already present, no request made", saved.data_date)
        return saved

    # The server stops after its own limit, so the client waits slightly longer.
    timeout = httpx2.Timeout(settings.overpass_timeout_seconds + 30, connect=15)
    with client or httpx2.Client(timeout=timeout) as session:
        session.headers["User-Agent"] = USER_AGENT
        for attempt in range(1, ATTEMPTS + 1):
            logger.info("Requesting roads from Overpass, attempt %d", attempt)
            try:
                content = fetch(session, settings.overpass_url, query)
                data_date = read_data_date(content)
                break
            except RetryableError as exc:
                logger.warning("The request failed: %s", exc)
                if attempt == ATTEMPTS:
                    raise PipelineError(
                        f"Overpass failed after {ATTEMPTS} attempts: {exc}"
                    ) from exc
                wait = exc.wait_seconds or FIRST_WAIT_SECONDS * 2 ** (attempt - 1)
                sleep(min(wait, LONGEST_WAIT_SECONDS))

    extract = Extract(
        query=query,
        url=settings.overpass_url,
        data_date=data_date,
        downloaded_at=datetime.now(UTC).isoformat(timespec="seconds"),
        sha256=hashlib.sha256(content).hexdigest(),
        bytes=len(content),
    )
    paths.raw.mkdir(parents=True, exist_ok=True)
    # The checksum in the details makes an interrupted replacement invalid.
    for target, data in (
        (paths.extract, content),
        (paths.extract_details, json.dumps(asdict(extract), indent=2).encode()),
    ):
        partial = target.with_name(f"{target.name}.part")
        partial.write_bytes(data)
        os.replace(partial, target)
    return extract
