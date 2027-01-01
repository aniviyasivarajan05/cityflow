import argparse
import logging
import sys

from data_pipeline.config import Paths
from data_pipeline.errors import PipelineError
from deep_learning import replay, results
from deep_learning.config import DeepPaths
from deep_learning.stages import STAGES, DeepWorkflow
from forecasting.datasets import load_panel
from forecasting.errors import ForecastingError
from forecasting.stages import Workflow

HELP = {
    "trial": "measure time and memory of short training runs",
    "audit": "check that the inputs cannot use the future",
    "tune": "compare a small set of settings on validation data",
    "train": "train every network with every seed",
    "validate": "compare the networks with the current model and decide",
    "test": "score all networks on the test period, once",
    "measure": "measure size and speed",
    "report": "write the results",
    "load": "store the comparison in PostgreSQL, not part of run",
    "replay": "use the chosen network for the Forecast Center, not part of run",
}


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m deep_learning")
    parser.add_argument("command", choices=[*HELP, "run"], metavar="command")
    parser.epilog = "; ".join(f"{name}: {text}" for name, text in HELP.items()) + "; run: all"
    options = parser.parse_args(arguments)

    log = DeepPaths("").root / "logs" / "deep-learning.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        handlers=[logging.StreamHandler(), logging.FileHandler(log, encoding="utf-8")],
    )
    for name in ("alembic", "mlflow", "matplotlib", "httpx2"):
        logging.getLogger(name).setLevel(logging.WARNING)
    try:
        workflow = DeepWorkflow(Workflow(source=lambda: load_panel(Paths())))
        commands = (*STAGES, "report") if options.command == "run" else (options.command,)
        for command in commands:
            if command == "report":
                results.write(workflow)
            elif command == "load":
                results.store(workflow)
            elif command == "replay":
                replay.run(workflow)
            else:
                getattr(workflow, command)()
    except (ForecastingError, PipelineError) as exc:
        logging.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
