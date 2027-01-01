import argparse
import logging
import sys
from functools import partial

from redis.exceptions import RedisError

from data_pipeline.errors import PipelineError
from simulation.closures import ScenarioRunner
from simulation.days import DayRunner, read_day_settings, run_control
from simulation.errors import SimulationError
from simulation.report import write_report
from simulation.scenarios import read_settings
from simulation.signal_report import write_signal_report
from simulation.signal_storage import load_signals
from simulation.signal_study import SignalStudy
from simulation.stages import Workflow
from simulation.state import read_json
from simulation.storage import load_results
from simulation.trials import read_trials, run_trials
from simulation.twin_storage import ScenarioStore, save_settings
from simulation.worker import Worker, open_queue

logger = logging.getLogger("simulation")


def run_load(workflow: Workflow) -> None:
    if read_json(workflow.paths.summary)["version"] != workflow.version:
        raise SimulationError(
            "The results belong to other roads or assumptions. Run the simulate and summarise "
            "stages first"
        )
    # Both pages change at the same moment, so earlier scenarios are outdated at once.
    runner = ScenarioRunner(workflow, read_settings())
    also = partial(save_settings, runner=runner)
    for name, count in load_results(workflow.paths, also=also).items():
        logger.info("%s: %d", name, count)


def run_setup(workflow: Workflow) -> None:
    store, runner = ScenarioStore(), ScenarioRunner(workflow, read_settings())
    store.migrate()
    store.check_weekday(runner)
    changed = store.save_settings(runner)
    logger.info("Settings of the Digital Twin: %s", "saved" if changed else "unchanged")


def run_examples(workflow: Workflow) -> None:
    store, runner = ScenarioStore(), ScenarioRunner(workflow, read_settings())
    store.migrate()
    store.check_weekday(runner)
    store.save_settings(runner)
    logger.info("%d examples were added to the queue", store.add_examples(runner))


def run_worker(workflow: Workflow) -> None:
    store, runner = ScenarioStore(), ScenarioRunner(workflow, read_settings())
    store.migrate()
    store.check_weekday(runner)
    store.save_settings(runner)
    try:
        Worker(runner, store, open_queue()).run()
    except KeyboardInterrupt:
        logger.info("The worker has stopped")


def run_days(workflow: Workflow) -> None:
    summary = DayRunner(workflow, read_day_settings()).run()
    for run in summary["runs"]:
        logger.info("%s", run)


def run_unused_road(workflow: Workflow) -> None:
    result = run_control(ScenarioRunner(workflow, read_settings()), read_day_settings())
    logger.info(
        "%d of %d roads differ clearly, %d of them with at least 10 vehicles",
        result["roads_clear"],
        result["roads"],
        result["roads_clear_with_traffic"],
    )


def run_signal_test(workflow: Workflow) -> None:
    logger.info("One run took %.0f seconds", SignalStudy(workflow).test()["seconds"])


def run_signal_tuning(workflow: Workflow) -> None:
    study = SignalStudy(workflow)
    logger.info("Chosen with the tuning seeds: %s", study.tune()["chosen"])
    logger.info("Minutes of simulation: %s", study.get_minutes())


def run_signal_comparison(workflow: Workflow) -> None:
    study = SignalStudy(workflow)
    results = study.compare()
    write_signal_report(study.folder / "signal-report.md", results, study.settings)
    logger.info("Minutes of simulation: %s", results["minutes"])


def run_signal_load(workflow: Workflow) -> None:
    study = SignalStudy(workflow)
    changed = load_signals(read_json(study.results), study)
    logger.info("Signal comparison: %d changed rows", changed)


SIGNAL_COMMANDS = {
    "signals-test": (run_signal_test, "measure how long one run with signals takes"),
    "signals-tune": (run_signal_tuning, "calculate the signal plans on the tuning seeds"),
    "signals-compare": (run_signal_comparison, "compare the plans on the comparison seeds"),
    "signals-load": (run_signal_load, "load the signal comparison into PostgreSQL"),
}

DAY_COMMANDS = {
    "days": (run_days, "simulate further normal days and days with incidents"),
    "control": (run_unused_road, "close an almost unused road, which should change nothing"),
}

TWIN_COMMANDS = {
    "setup": (run_setup, "store the settings of the Digital Twin for the API"),
    "examples": (run_examples, "add the example scenarios to the queue"),
    "worker": (run_worker, "run queued scenarios until Ctrl+C is pressed"),
}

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
    others = DAY_COMMANDS | TWIN_COMMANDS | SIGNAL_COMMANDS
    for name, (_, description) in others.items():
        commands.add_parser(name, help=description)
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
        if command in others:
            others[command][0](workflow)
            return 0
        # The test is part of the simulate stage.
        chosen = [name for name in STAGES if name != "test"] if command == "run" else [command]
        for name in chosen:
            logger.info("Stage: %s", name)
            STAGES[name][0](workflow)
    except RedisError as exc:
        logger.error("Redis cannot be reached. Start it with `docker compose up -d`. (%s)", exc)
        return 1
    except (SimulationError, PipelineError) as exc:
        logger.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
