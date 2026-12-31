import argparse
import logging
import sys

from data_pipeline.errors import PipelineError
from simulation.errors import SimulationError
from simulation.report import write_report
from simulation.stages import Workflow
from simulation.storage import load_results
from simulation.trials import read_trials, run_trials

logger = logging.getLogger("simulation")


def run_load(workflow: Workflow) -> None:
    for name, count in load_results(workflow.paths).items():
        logger.info("%s: %d", name, count)


STAGES = {
    "network": (Workflow.network, "convert the roads, match and check them"),
    "test": (Workflow.test, "run a short peak and estimate the time of all runs"),
    "simulate": (Workflow.simulate, "run the reference and all seeds, after the test"),
    "summarise": (Workflow.summarise, "combine the seeds and check them for problems"),
    "load": (run_load, "load the results into PostgreSQL"),
    "report": (lambda workflow: write_report(workflow.paths), "write the simulation report"),
}


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m simulation")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, (_, description) in STAGES.items():
        commands.add_parser(name, help=description)
    trials = commands.add_parser("trials", help="compare settings on short runs")
    trials.add_argument("names", nargs="*", help="only these trials of trials.toml")
    commands.add_parser("run", help="run every stage above in order")
    chosen_arguments = parser.parse_args(arguments)
    command = chosen_arguments.command

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    logging.getLogger("alembic").setLevel(logging.WARNING)
    try:
        workflow = Workflow.create()
        if command == "trials":
            names = set(chosen_arguments.names)
            if unknown := names - {trial.name for trial in read_trials()}:
                raise SimulationError(f"Unknown trials: {', '.join(sorted(unknown))}")
            run_trials(workflow, names or None)
            return 0
        # The test is part of the simulate stage.
        chosen = [name for name in STAGES if name != "test"] if command == "run" else [command]
        for name in chosen:
            logger.info("Stage: %s", name)
            STAGES[name][0](workflow)
    except (SimulationError, PipelineError) as exc:
        logger.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
