import argparse
import logging
import sys
from collections.abc import Callable
from dataclasses import asdict

from data_pipeline import reporting
from data_pipeline.analysis import analyse
from data_pipeline.cleaning import clean, get_local_hours, split
from data_pipeline.config import NetworkPaths, Paths, read_rules
from data_pipeline.dataset import FILES
from data_pipeline.download import download
from data_pipeline.errors import PipelineError
from data_pipeline.flat_review import review_flat_readings
from data_pipeline.network.stages import NETWORK_STAGES
from data_pipeline.sources import read_raw
from data_pipeline.shared_days import compare_shared_days, summarise_shared_days
from data_pipeline.storage.parquet import read_readings, write_analysis, write_dataset
from data_pipeline.storage.postgres import load
from data_pipeline.validation import validate, write_findings

logger = logging.getLogger("data_pipeline")


def run_download(paths: Paths) -> None:
    logger.info("%d files downloaded", download(FILES, paths.raw))


def run_validate(paths: Paths) -> None:
    findings = validate(read_raw(paths.raw), read_rules())
    write_findings(findings, paths.validation)
    for finding in findings:
        level = logging.WARNING if finding.level == "warning" else logging.INFO
        logger.log(level, "%s: %s", finding.check, finding.message)


def run_clean(paths: Paths) -> None:
    rules = read_rules()
    raw = read_raw(paths.raw)
    # Cleaning relies on these conditions, so it never starts from unusable data.
    validate(raw, rules)
    data = clean(raw.speeds, rules)
    shared_days = compare_shared_days(raw, data.copied_days)
    review = {
        "rules": asdict(rules),
        "flat_readings": review_flat_readings(
            data.source, get_local_hours(data.index), raw.connection_weights, rules
        ),
        "shared_days": summarise_shared_days(shared_days, data.copied_days),
    }
    rows = write_dataset(raw, data, split(data.index), review, shared_days, paths)
    logger.info("%d readings written to %s", rows, paths.readings)


def run_analyse(paths: Paths) -> None:
    analysis = analyse(read_readings(paths), read_rules())
    write_analysis(analysis, paths)
    logger.info("%(analysed)d of %(total)d readings analysed", analysis.results["readings"])


def run_load(paths: Paths) -> None:
    for name, count in load(paths).items():
        logger.info("%s: %d", name, count)


def run_report(paths: Paths) -> None:
    report = reporting.write_report(paths)
    logger.info("Coverage is %s%%", report["quality"]["coverage_percent"])
    logger.info("Report written to %s", paths.report_markdown)


STAGES: dict[str, tuple[Callable[[Paths], None], str]] = {
    "download": (run_download, "download the source files and verify their checksums"),
    "validate": (run_validate, "check the source files"),
    "clean": (run_clean, "write the cleaned readings as Parquet"),
    "analyse": (run_analyse, "calculate free-flow speeds, congestion and patterns"),
    "load": (run_load, "load sensors and analysis results into PostgreSQL"),
    "report": (run_report, "write the data quality report"),
}


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m data_pipeline")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, (_, description) in STAGES.items():
        commands.add_parser(name, help=description)
    commands.add_parser("run", help="run every stage above in order")
    network = commands.add_parser(
        "network", help="import the road network of the city, independent of `run`"
    )
    network.add_argument(
        "stage",
        nargs="?",
        choices=NETWORK_STAGES,
        help="one step only: "
        + "; ".join(f"{name}: {text}" for name, (_, text) in NETWORK_STAGES.items()),
    )
    network.add_argument(
        "--refresh",
        action="store_true",
        help="request new data even if a valid extract is present",
    )
    options = parser.parse_args(arguments)
    command = options.command

    logging.basicConfig(level=logging.INFO, format="%(levelname)-7s %(message)s")
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    try:
        if command == "network":
            for name in [options.stage] if options.stage else NETWORK_STAGES:
                logger.info("Stage: %s", name)
                NETWORK_STAGES[name][0](NetworkPaths(), options.refresh)
            return 0
        for name in STAGES if command == "run" else [command]:
            logger.info("Stage: %s", name)
            STAGES[name][0](Paths())
    except PipelineError as exc:
        logger.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
