import argparse
import logging
import sys

from alerts.errors import AlertsError
from data_pipeline.errors import PipelineError
from forecasting.errors import ForecastingError

logger = logging.getLogger("alerts")

COMMANDS = {
    "choose": "compare the methods on the validation period and choose their limits",
    "test": "evaluate the choice on the test period, once",
    "replay": "list the alerts of the test period",
    "simulated": "evaluate and list the alerts of the simulated days",
    "load": "store both lists in PostgreSQL",
    "report": "write the report",
}


def run(command: str, allow_retest: bool = False) -> None:
    # Each command loads only what it needs.
    from alerts.config import AlertPaths

    paths = AlertPaths()
    if command in ("choose", "test", "replay"):
        from alerts.historical import Historical
        from alerts.readings import load_history

        historical = Historical(load_history, paths=paths)
        if command == "choose":
            result = historical.choose()
            for name, row in result["methods"].items():
                logger.info(
                    "%-9s %.1f%% found, %.3f alerts per sensor and day",
                    name,
                    100 * row["share_found"],
                    row["alerts_per_sensor_day"],
                )
            logger.info("Chosen: %s", result["selected"])
        elif command == "test":
            for name, row in historical.test(allow_retest)["methods"].items():
                logger.info(
                    "%-9s %.1f%% found, %.3f alerts per sensor and day",
                    name,
                    100 * row["all"]["share_found"],
                    row["alerts_per_sensor_day"],
                )
        else:
            logger.info("%d alerts", len(historical.replay()["alerts"]))
    elif command == "simulated":
        from alerts.simulated import run_simulated

        run_simulated(paths)
    elif command == "load":
        from alerts.storage import load_alerts

        for source, counts in load_alerts(paths).items():
            logger.info("%s: %s", source, counts)
    else:
        from alerts.reporting import write_report

        write_report(paths)


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m alerts")
    parser.add_argument("command", choices=[*COMMANDS, "run"], metavar="command")
    parser.add_argument(
        "--allow-retest",
        action="store_true",
        help="evaluate again on a test period that was already used",
    )
    parser.epilog = "; ".join(f"{name}: {text}" for name, text in COMMANDS.items()) + "; run: all"
    options = parser.parse_args(arguments)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    logging.getLogger("alembic").setLevel(logging.WARNING)
    try:
        for name in COMMANDS if options.command == "run" else [options.command]:
            logger.info("Step: %s", name)
            run(name, options.allow_retest)
    except (AlertsError, ForecastingError, PipelineError) as exc:
        logger.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
