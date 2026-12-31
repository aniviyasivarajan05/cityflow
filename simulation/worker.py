"""Runs the scenarios of the Digital Twin one after another, apart from the API."""

import json
import logging
import shutil
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from data_pipeline.config import PROJECT_ROOT
from simulation.closures import ScenarioRunner, Times, run_scenario
from simulation.comparison import compare_runs
from simulation.errors import RunCancelledError, SimulationError
from simulation.outputs import read_last_step
from simulation.processes import stay_awake
from simulation.scenarios import Scenario
from simulation.twin_storage import ScenarioStore

logger = logging.getLogger(__name__)

# The API uses the same keys.
QUEUE_KEY = "cityflow:digital-twin:queue"
WORKER_KEY = "cityflow:digital-twin:worker"
# The page reports a missing worker once this sign of life has expired.
WORKER_SECONDS = 20
BEAT_SECONDS = 3
WAIT_SECONDS = 5
# Only one worker at a time may hold this lock of the database.
LOCK_NUMBER = 7_204_118
KEPT_BASELINES = 6
# Time for preparation and evaluation, as a share of the progress
RUNS_SHARE = 0.95


class RedisSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    redis_host: str = "127.0.0.1"
    redis_port: int = Field(default=6379, ge=1, le=65535)


def open_queue(settings: RedisSettings | None = None) -> Redis:
    settings = settings or RedisSettings()
    return Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        decode_responses=True,
        socket_connect_timeout=5,
        socket_timeout=WAIT_SECONDS + 5,
    )


@dataclass
class Job:
    """The scenario that is running, as seen by the thread that watches it."""

    number: str
    runner: ScenarioRunner
    scenario: Scenario
    stop: threading.Event = field(default_factory=threading.Event)
    started: float = field(default_factory=time.monotonic)
    step: str = "Preparing the trips"
    timed_out: bool = False

    def measure_progress(self) -> float:
        """Simulated part of all runs. The runs write their time every simulated minute."""
        times = Times.of(self.scenario, self.runner.settings)
        shares = []
        for seed in self.runner.settings.runs["seeds"]:
            for folder in (
                self.runner.get_baseline(self.scenario, seed),
                self.runner.get_case(self.number, seed),
            ):
                if folder.result.exists():
                    shares.append(1.0)
                    continue
                second = read_last_step(folder.steps)
                done = 0.0 if second is None else second - times.begin
                shares.append(min(max(done / (times.end - times.begin), 0.0), 1.0))
        return RUNS_SHARE * sum(shares) / len(shares)


class Worker:
    def __init__(
        self,
        runner: ScenarioRunner,
        store: ScenarioStore,
        queue: Redis,
        beat_seconds: float = BEAT_SECONDS,
        run: Callable[..., Any] = run_scenario,
        compare: Callable[..., Any] = compare_runs,
    ) -> None:
        self.runner, self.store, self.queue = runner, store, queue
        self.beat_seconds = beat_seconds
        self.run_scenario, self.compare = run, compare
        self.closing = threading.Event()
        self.job: Job | None = None

    # Signs of life, progress, cancellation and the time limit

    def beat(self) -> None:
        content = {
            "version": self.runner.version,
            "scenario": self.job.number if self.job else None,
            "seen_at": datetime.now(UTC).isoformat(),
        }
        self.queue.set(WORKER_KEY, json.dumps(content), ex=WORKER_SECONDS)

    def watch(self) -> None:
        """Runs in a thread of its own until the worker ends."""
        while not self.closing.wait(self.beat_seconds):
            try:
                self.beat()
            except RedisError as exc:
                logger.warning("Redis cannot be reached: %s", exc)
            if (job := self.job) is not None:
                try:
                    self.check(job)
                except (SQLAlchemyError, OSError) as exc:
                    logger.warning("The progress cannot be saved: %s", exc)

    def check(self, job: Job) -> None:
        limit = 60 * self.runner.settings.runs["time_limit_minutes"]
        if time.monotonic() - job.started > limit:
            job.timed_out = True
            job.stop.set()
        elif not self.store.report(job.number, job.measure_progress(), job.step):
            job.stop.set()

    # Scenarios

    def handle(self, number: str) -> None:
        """Run one scenario and store its state, whatever happens."""
        claimed = self.store.claim(number)
        if claimed is None:
            return
        version, scenario = claimed
        logger.info("%s: %s at the level %s", number, scenario.name, scenario.level)
        job = Job(number, self.runner, scenario)
        try:
            if version != self.runner.version:
                raise SimulationError(
                    "The roads or the settings of the simulation changed after this scenario "
                    "was added. Add it again"
                )
            self.check_roads()
            self.job = job
            with stay_awake():
                self.simulate(job)
        except RunCancelledError:
            if job.timed_out:
                minutes = self.runner.settings.runs["time_limit_minutes"]
                self.store.end(
                    number, "failed", f"The simulation took longer than {minutes} minutes"
                )
                logger.error("%s reached the time limit", number)
            else:
                self.store.end(number, "cancelled")
                logger.info("%s was cancelled", number)
        except SimulationError as exc:
            self.store.end(number, "failed", str(exc))
            logger.error("%s failed: %s", number, exc)
        except KeyboardInterrupt:
            self.store.release(number)
            logger.info("%s starts again with the next worker", number)
            raise
        except SQLAlchemyError:
            raise
        except Exception:
            logger.exception("%s failed", number)
            self.store.end(number, "failed", "An unexpected error occurred in the worker")
        finally:
            self.job = None
            shutil.rmtree(self.runner.get_case(number, 0).path.parent, ignore_errors=True)
            self.remove_old_baselines()

    def check_roads(self) -> None:
        """A result must not mix the roads of this process with replaced files."""
        workflow = self.runner.workflow
        if workflow.read_version() != workflow.version:
            raise SimulationError(
                "The simulated roads were replaced while the worker was running. Restart the "
                "worker and add the scenario again"
            )

    def simulate(self, job: Job) -> None:
        seeds = self.runner.settings.runs["seeds"]
        reused = all(
            self.runner.get_baseline(job.scenario, seed).result.exists() for seed in seeds
        )

        def report(done: int, total: int, step: str) -> None:
            job.step = step

        trips, impossible, roads = self.run_scenario(
            self.runner, job.scenario, job.number, report, job.stop
        )
        job.step = "Comparing the runs"
        results, segments = self.compare(
            self.runner, job.scenario, job.number, trips, impossible, roads
        )
        if job.stop.is_set():
            raise RunCancelledError("The scenario was cancelled")
        self.check_roads()
        seconds = time.monotonic() - job.started
        if not self.store.finish(job.number, results, segments, seconds, reused):
            raise RunCancelledError("The scenario was cancelled")
        logger.info("%s finished after %.0f seconds", job.number, seconds)

    def remove_old_baselines(self) -> None:
        """Keep the files of the baselines used last. The results are in the database."""
        parent = self.runner.paths.scenarios / self.runner.version / "baselines"
        if not parent.exists():
            return
        folders = sorted(parent.iterdir(), key=lambda path: path.stat().st_mtime, reverse=True)
        for folder in folders[KEPT_BASELINES:]:
            shutil.rmtree(folder, ignore_errors=True)

    def fill_queue(self) -> None:
        """Redis may have lost entries. The database knows every scenario that waits."""
        self.queue.delete(QUEUE_KEY)
        if waiting := self.store.list_queued():
            self.queue.rpush(QUEUE_KEY, *waiting)

    def recover(self) -> None:
        for number, state in self.store.recover().items():
            logger.warning("%s was interrupted and is now %s", number, state)
        self.fill_queue()

    def work_once(self, wait_seconds: int = WAIT_SECONDS) -> bool:
        """Handle the next scenario. False if none was waiting."""
        entry = self.queue.blpop([QUEUE_KEY], timeout=wait_seconds)
        if entry is None:
            if waiting := self.store.list_queued():
                self.queue.rpush(QUEUE_KEY, *waiting)
            return False
        self.handle(entry[1])
        return True

    def run(self) -> None:
        """Work until the process ends. A second worker does not start."""
        with self.store.engine.connect() as connection:
            found = connection.execute(
                text("SELECT pg_try_advisory_lock(:number)"), {"number": LOCK_NUMBER}
            )
            if not found.scalar():
                raise SimulationError("Another worker is already running")
            connection.commit()
            self.recover()
            self.beat()
            watcher = threading.Thread(target=self.watch, daemon=True)
            watcher.start()
            logger.info("The worker is waiting for scenarios. Press Ctrl+C to stop it")
            try:
                while True:
                    try:
                        self.work_once()
                    except RedisError as exc:
                        logger.warning("Redis cannot be reached: %s", exc)
                        time.sleep(WAIT_SECONDS)
            finally:
                self.closing.set()
                if self.job is not None:
                    self.job.stop.set()
                watcher.join(2 * WAIT_SECONDS)
                try:
                    self.queue.delete(WORKER_KEY)
                except RedisError:
                    logger.debug("The sign of life expires by itself")
