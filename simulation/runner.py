"""Runs SUMO for each seed, several at a time, and keeps finished runs."""

import hashlib
import logging
import math
import os
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from simulation.assumptions import END_HOUR, INTERVAL_MINUTES, START_HOUR, Assumptions
from simulation.demand import summarise_trips, write_trips
from simulation.outputs import read_statistics
from simulation.roadside import write_crossings
from simulation.state import read_json, write_json
from simulation.sumo import run_program

logger = logging.getLogger(__name__)

INTERVAL_SECONDS = INTERVAL_MINUTES * 60
SUMMARY_SECONDS = 60
MOST_WORKERS = 6


@dataclass(frozen=True)
class RunFolder:
    path: Path

    @property
    def trips(self) -> Path:
        return self.path / "trips.xml"

    @property
    def additional(self) -> Path:
        return self.path / "outputs.add.xml"

    @property
    def edges(self) -> Path:
        return self.path / "edges.xml"

    @property
    def statistics(self) -> Path:
        return self.path / "statistics.xml"

    @property
    def steps(self) -> Path:
        return self.path / "steps.xml"

    @property
    def people(self) -> Path:
        """When people hold up traffic at the crossings."""
        return self.path / "people.add.xml"

    @property
    def incidents(self) -> Path:
        """Vehicles that block a lane and slow sections. Only days with incidents have it."""
        return self.path / "incidents.add.xml"

    @property
    def stops(self) -> Path:
        return self.path / "stops.xml"

    @property
    def test_cars(self) -> Path:
        return self.path / "test-cars.xml"

    @property
    def log(self) -> Path:
        return self.path / "sumo.log"

    @property
    def result(self) -> Path:
        """Written last, so a folder with this file is complete."""
        return self.path / "result.json"


def count_workers() -> int:
    """Use at most half of the processors, so the computer stays usable."""
    return max(1, min(MOST_WORKERS, (os.cpu_count() or 2) // 2))


def write_outputs(folder: RunFolder, begin: int, interval: int | None) -> None:
    frequency = f' freq="{interval}"' if interval else ""
    folder.additional.write_text(
        "<additional>"
        f'<edgeData id="roads" file="{folder.edges.name}" begin="{begin}"{frequency} '
        'excludeEmpty="true" writeAttributes="sampledSeconds waitingTime speed departed '
        'arrived entered left teleported"/></additional>',
        encoding="utf-8",
    )


def build_options(
    net: Path, folder: RunFolder, assumptions: Assumptions, seed: int, begin: int, end: int | None
) -> list[str | Path]:
    options = [
        *("--net-file", net),
        *("--route-files", folder.trips),
        *("--additional-files", f"{folder.additional},{folder.people}"),
        *("--stop-output", folder.stops),
        *("--vehroute-output", folder.test_cars),
        "--vehroute-output.route-length",
        *("--device.vehroute.probability", 0),
        *("--statistic-output", folder.statistics),
        *("--summary-output", folder.steps),
        *("--summary-output.period", SUMMARY_SECONDS),
        *("--begin", begin),
        *("--seed", seed),
        *("--lateral-resolution", assumptions["vehicles.lateral_resolution_m"]),
        *("--routing-algorithm", "astar"),
        *("--device.rerouting.probability", assumptions["routes.informed_share"]),
        *("--device.rerouting.period", 300),
        *("--device.rerouting.adaptation-interval", 10),
        *("--device.rerouting.adaptation-steps", 30),
        *("--weights.random-factor", assumptions["routes.random_factor"]),
        *("--weights.priority-factor", assumptions["routes.main_road_preference"]),
        *("--time-to-impatience", assumptions["vehicles.impatience_seconds"]),
        *("--time-to-teleport", assumptions["runs.teleport_seconds"]),
        # Vehicles that overlap are counted and drive on.
        *("--collision.action", "warn"),
        *("--xml-validation", "never"),
        "--no-step-log",
        "--duration-log.statistics",
    ]
    if end is not None:
        options += ["--end", end]
    return [str(option) for option in options]


def simulate(
    net: Path,
    folder: RunFolder,
    trips: pd.DataFrame,
    assumptions: Assumptions,
    seed: int,
    begin: int,
    end: int | None,
    record_from: int,
    interval: int | None = INTERVAL_SECONDS,
    signals: dict[str, tuple[int, float, bool]] | None = None,
    test_cars: Sequence[tuple[float, str]] = (),
    people: bool = True,
    incidents: str | None = None,
) -> dict:
    """Run one simulation, or return the result of an earlier one with the same input.

    `incidents` is a further file for SUMO.
    """
    test_cars = [car for car in test_cars if begin <= car[0] < (end or math.inf)]
    write_trips(trips, assumptions, folder.trips, test_cars)
    groups = write_crossings(
        folder.people, signals or {}, assumptions, seed if people else None
    )
    content = folder.trips.read_bytes() + folder.people.read_bytes()
    if incidents is not None:
        folder.incidents.write_text(incidents, encoding="utf-8")
        content += folder.incidents.read_bytes()
    checksum = hashlib.sha256(content).hexdigest()
    if folder.result.exists():
        result = read_json(folder.result)
        if result.get("trips_sha256") == checksum:
            logger.info("%s is already complete", folder.path.name)
            return result
        folder.result.unlink()
    write_outputs(folder, record_from, interval)
    options = build_options(net, folder, assumptions, seed, begin, end)
    if incidents is not None:
        options[options.index("--additional-files") + 1] += f",{folder.incidents}"
    seconds = run_program("sumo", options, folder.log)
    result = {
        "seed": seed,
        "wall_seconds": round(seconds, 1),
        "demand": summarise_trips(trips, assumptions),
        "requested": len(trips) + len(test_cars),
        "test_cars": len(test_cars),
        "crossing_groups": groups,
        "trips_sha256": checksum,
        "statistics": read_statistics(folder.statistics),
    }
    write_json(folder.result, result)
    logger.info("%s took %.0f seconds", folder.path.name, seconds)
    return result


def simulate_day(
    net: Path,
    folder: RunFolder,
    trips: pd.DataFrame,
    assumptions: Assumptions,
    seed: int,
    signals: dict[str, tuple[int, float, bool]] | None = None,
    test_cars: Sequence[tuple[float, str]] = (),
    incidents: str | None = None,
) -> dict:
    return simulate(
        net,
        folder,
        trips,
        assumptions,
        seed,
        begin=assumptions.start_seconds,
        end=END_HOUR * 3600,
        record_from=START_HOUR * 3600,
        signals=signals,
        test_cars=test_cars,
        incidents=incidents,
    )


def run_parallel(jobs: Sequence[Callable[[], dict]]) -> list[dict]:
    """Each job waits for a program of its own, so threads are enough."""
    with ThreadPoolExecutor(count_workers()) as pool:
        futures = [pool.submit(job) for job in jobs]
        return [future.result() for future in futures]


def estimate_minutes(tests: list[dict], days: int, extra_steps: float, trips: int) -> dict:
    """Project the time of all runs from short ones that also ran at the same time."""
    steps = sum(test["statistics"]["vehicle_seconds"] for test in tests)
    seconds = sum(test["wall_seconds"] for test in tests)
    inserted = sum(test["statistics"]["inserted"] for test in tests)
    speed = steps / seconds
    per_trip = steps / inserted
    day_minutes = trips * per_trip / speed / 60
    batches = -(-(days + 1) // count_workers())
    return {
        "vehicle_seconds_per_second": round(speed),
        "seconds_per_trip": round(per_trip, 1),
        "minutes_per_day": round(day_minutes, 1),
        "reference_minutes": round(extra_steps / speed / 60, 1),
        "workers": count_workers(),
        "total_minutes": round(batches * max(day_minutes, extra_steps / speed / 60), 1),
    }
