import argparse
import logging
import sys

from data_pipeline.errors import PipelineError
from forecasting.config import ForecastPaths
from forecasting.errors import ForecastingError
from forecasting.stages import STAGES, Workflow

HELP = {
    "prepare": "count the windows of each period",
    "audit": "check that forecasts cannot use the future",
    "tune": "choose parameters on blocks of the training period",
    "train": "train every model",
    "validate": "compare models, select one and calibrate intervals",
    "test": "score all models on the test period, once",
    "explain": "calculate SHAP values of the selected model",
    "package": "save the selected model and check the saved copy",
    "report": "write the evaluation report",
}


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m forecasting")
    parser.add_argument("command", choices=[*STAGES, "run"], metavar="command")
    parser.add_argument(
        "--allow-retest",
        action="store_true",
        help="score another run on a test period that was already used",
    )
    parser.epilog = "; ".join(f"{name}: {text}" for name, text in HELP.items()) + "; run: all"
    options = parser.parse_args(arguments)

    log = ForecastPaths().log
    log.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        handlers=[logging.StreamHandler(), logging.FileHandler(log, encoding="utf-8")],
    )
    for name in ("alembic", "mlflow", "matplotlib", "httpx2"):
        logging.getLogger(name).setLevel(logging.WARNING)
    try:
        workflow = Workflow()
        for name in STAGES if options.command == "run" else [options.command]:
            logger = logging.getLogger("forecasting")
            logger.info("Stage: %s", name)
            if name == "test":
                workflow.test(options.allow_retest)
            else:
                getattr(workflow, name)()
    except (ForecastingError, PipelineError) as exc:
        logging.getLogger("forecasting").error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
