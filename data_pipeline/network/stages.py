"""The steps of the `network` command."""

import logging
from collections.abc import Callable
from dataclasses import asdict

from data_pipeline.config import NetworkPaths, NetworkSettings, read_settings
from data_pipeline.errors import PipelineError
from data_pipeline.network import overpass
from data_pipeline.network.analysis import (
    calculate_betweenness,
    rank_junctions,
    summarise_network,
)
from data_pipeline.network.graph import Area, build_network, mark_routable
from data_pipeline.network.report import write_report
from data_pipeline.network.rules import find_rules
from data_pipeline.network.validation import validate_network
from data_pipeline.storage.network import load_network, read_results, write_network

logger = logging.getLogger(__name__)

# Below this share of the length, a broken extract is more likely than separate roads.
SMALLEST_MAIN_SHARE = 0.5


def run_download(paths: NetworkPaths, refresh: bool = False) -> None:
    extract = overpass.download_extract(read_settings(NetworkSettings), paths, refresh)
    logger.info("Extract with data from %s, SHA-256 %s", extract.data_date, extract.sha256)


def run_build(paths: NetworkPaths, refresh: bool = False) -> None:
    settings = read_settings(NetworkSettings)
    extract, elements = overpass.load_extract(paths)
    if extract.query != overpass.build_query(settings):
        raise PipelineError(
            "The extract belongs to other settings. Run `network download` first."
        )
    area = Area(
        settings.city_longitude, settings.city_latitude, settings.network_radius_km * 1000
    )
    network = build_network(elements, area)
    rules = find_rules(network, elements)
    findings = validate_network(network, rules, settings.network_drive_on_left)
    for finding in findings:
        level = logging.WARNING if finding.level == "warning" else logging.INFO
        logger.log(level, "%s: %s", finding.check, finding.message)

    logger.info("Calculating the importance of junctions, up to one minute")
    places = calculate_betweenness(network)
    rank_junctions(network)
    summary = summarise_network(network, mark_routable(network), places)
    summary["driving_rules"] = rules.summarise()
    if summary["routing"]["length_km"] < SMALLEST_MAIN_SHARE * summary["length_km"]:
        raise PipelineError("Less than half of the roads are connected with each other")
    results = {
        "area": {
            "city": settings.city_name,
            "longitude": settings.city_longitude,
            "latitude": settings.city_latitude,
            "radius_km": settings.network_radius_km,
        },
        "source": {
            "name": overpass.TITLE,
            "url": overpass.SOURCE_URL,
            "licence": overpass.LICENCE,
            "licence_url": overpass.LICENCE_URL,
            "attribution": overpass.ATTRIBUTION,
        },
        "extract": asdict(extract),
        "summary": summary | {"findings": [asdict(finding) for finding in findings]},
    }
    write_network(network, rules, results, paths)
    logger.info(
        "%d junctions and %d segments with %.1f km",
        summary["junctions"],
        summary["segments"],
        summary["length_km"],
    )


def run_load(paths: NetworkPaths, refresh: bool = False) -> None:
    for name, count in load_network(paths).items():
        logger.info("%s: %d", name, count)


def run_report(paths: NetworkPaths, refresh: bool = False) -> None:
    write_report(read_results(paths), paths)
    logger.info("Report written to %s", paths.report)


NETWORK_STAGES: dict[str, tuple[Callable[[NetworkPaths, bool], None], str]] = {
    "download": (run_download, "save the roads around the city centre, once"),
    "build": (run_build, "build, check and analyse the graph"),
    "load": (run_load, "load junctions and segments into PostGIS"),
    "report": (run_report, "write the network report"),
}
