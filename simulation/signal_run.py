"""Runs one simulation in which the signals of the study follow a plan, and measures it.

SUMO runs inside this process, so each run is a process of its own:
`python -m simulation.signal_run <folder>`. The folder holds the prepared run.
"""

import pickle
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from simulation.errors import SimulationError
from simulation.signal_plans import (
    Reading,
    SignalHead,
    SignalPlan,
    check_states,
    list_greens,
)
from simulation.signals import Approach, Rules, SignalJunction
from simulation.state import write_json

JOB, MEASURED = "job.pickle", "signals.json"
STANDING_MS = 0.1  # A vehicle below this speed stands, as in the other results of SUMO
# A vehicle that was not seen for this long has left the approach another way.
FORGET_SECONDS = 30


@dataclass(frozen=True)
class SignalJob:
    options: tuple[str, ...]
    begin: int
    window: tuple[int, int]
    end: int
    junctions: tuple[SignalJunction, ...]
    plans: Mapping[str, SignalPlan]  # By key of the junction. Others have no signal.
    rules: Rules
    reach_m: float
    detector_m: float


@dataclass(frozen=True)
class Seen:
    """A vehicle on an approach, `distance` metres before the stop line."""

    number: str
    distance: float
    speed: float
    stopped: bool = False  # At a bus stop or at the kerb


@dataclass
class Visit:
    waited: int = 0
    stops: int = 0
    standing: bool = False
    last_seen: int = 0


@dataclass
class ApproachMeter:
    """Waiting, stops, queue and throughput of an approach within the time window.

    The waiting of a vehicle is all time for which it stood on the approach. Stops at a bus
    stop or at the kerb do not count.
    """

    window: tuple[int, int]
    visits: dict[str, Visit] = field(default_factory=dict)
    waits: list[int] = field(default_factory=list)
    stops: int = 0
    queues: list[int] = field(default_factory=list)
    turns: Counter = field(default_factory=Counter)  # By exit and kind of vehicle
    left_waiting: int = 0

    def step(
        self,
        second: int,
        seen: Iterable[Seen],
        find_exit: Callable[[str], tuple[str, str] | None],
    ) -> int:
        """Take the vehicles of a second and return how many of them stand.

        `find_exit` returns the exit and the kind of a vehicle that passed the stop line, and
        None for one that did not.
        """
        standing, present = 0, set()
        for vehicle in seen:
            present.add(vehicle.number)
            visit = self.visits.setdefault(vehicle.number, Visit())
            visit.last_seen = second
            stands = vehicle.speed < STANDING_MS and not vehicle.stopped
            visit.waited += stands
            visit.stops += stands and not visit.standing
            visit.standing = stands
            standing += stands
        first, last = self.window
        inside = first <= second < last
        for number in [n for n in self.visits if n not in present]:
            visit = self.visits[number]
            passed = find_exit(number)
            if passed is None and second - visit.last_seen < FORGET_SECONDS:
                continue
            del self.visits[number]
            if passed is not None and inside:
                self.waits.append(visit.waited)
                self.stops += visit.stops
                self.turns[passed] += 1
        if inside:
            self.queues.append(standing)
        if second == last - 1:
            # Someone may still wait at the end, longer than all who passed.
            self.left_waiting = max((v.waited for v in self.visits.values()), default=0)
        return standing

    def summarise(self) -> dict[str, Any]:
        count = len(self.waits)
        return {
            "vehicles": count,
            "wait_s": sum(self.waits) / count if count else None,
            "longest_wait_s": max([*self.waits, self.left_waiting]),
            "stops": self.stops / count if count else None,
            "queue": sum(self.queues) / max(len(self.queues), 1),
            "longest_queue": max(self.queues, default=0),
            "turns": [[*turn, number] for turn, number in sorted(self.turns.items())],
        }


class JunctionWatch:
    """Reads the vehicles around a junction from SUMO."""

    def __init__(self, sumo: Any, junction: SignalJunction, job: SignalJob) -> None:
        self.sumo, self.junction, self.job = sumo, junction, job
        self.meters = {edge: ApproachMeter(job.window) for edge in junction.approaches}
        self.lengths = {
            lane: sumo.lane.getLength(lane)
            for approach in junction.approaches.values()
            for lane in approach.lanes
        }
        self.beyond = {
            exit_edge: {lane.rsplit("_", 1)[0] for lane in lanes}
            for exit_edge, lanes in junction.exits.items()
        }
        self.inside = tuple(f":{node}_" for node in junction.nodes)

    def list_seen(self, approach: Approach) -> list[Seen]:
        vehicle, found = self.sumo.vehicle, []
        for lane, offset in approach.lanes.items():
            for number in self.sumo.lane.getLastStepVehicleIDs(lane):
                distance = offset + self.lengths[lane] - vehicle.getLanePosition(number)
                if distance <= self.job.reach_m:
                    speed = vehicle.getSpeed(number)
                    stopped = speed < STANDING_MS and vehicle.isStopped(number)
                    found.append(Seen(number, distance, speed, stopped))
        return found

    def find_exit(self, approach: Approach, number: str) -> tuple[str, str] | None:
        """The exit of a vehicle that is on the junction or beyond it."""
        vehicle = self.sumo.vehicle
        try:
            road = vehicle.getRoadID(number)
            route, position = vehicle.getRoute(number), vehicle.getRouteIndex(number)
        except self.sumo.TraCIException:
            return None  # The trip ended on the approach.
        past = [i for i in range(position + 1) if route[i] == approach.edge]
        if not past or past[-1] + 1 >= len(route):
            return None
        if road == approach.edge or (past[-1] == position and not road.startswith(self.inside)):
            return None
        return route[past[-1] + 1], vehicle.getTypeID(number)

    def step(self, second: int) -> Reading:
        standing, near = {}, {}
        for edge, approach in self.junction.approaches.items():
            seen = self.list_seen(approach)
            near[edge] = any(vehicle.distance <= self.job.detector_m for vehicle in seen)
            standing[edge] = self.meters[edge].step(
                second, seen, lambda number, road=approach: self.find_exit(road, number)
            )
        beyond = {
            edge: sum(self.sumo.lane.getLastStepHaltingNumber(lane) for lane in lanes)
            for edge, lanes in self.junction.exits.items()
        }
        return Reading(standing, near, beyond)


def run(folder: Path) -> None:
    import libsumo

    # The file was written by the process that started this one.
    job: SignalJob = pickle.loads((folder / JOB).read_bytes())
    libsumo.start(["sumo", *job.options])
    watches = {j.key: JunctionWatch(libsumo, j, job) for j in job.junctions}
    heads = {
        junction.key: SignalHead(junction, job.plans[junction.key], job.rules)
        for junction in job.junctions
        if junction.key in job.plans
    }
    states: dict[str, list[str]] = defaultdict(list)
    for head in heads.values():
        libsumo.trafficlight.setRedYellowGreenState(head.junction.signal, head.state)
    try:
        for second in range(job.begin, job.end):
            for key, head in heads.items():
                states[key].append(
                    libsumo.trafficlight.getRedYellowGreenState(head.junction.signal)
                )
            libsumo.simulationStep()
            for key, watch in watches.items():
                reading = watch.step(second)
                if key in heads:
                    head, before = heads[key], heads[key].state
                    if head.step(reading) != before:
                        libsumo.trafficlight.setRedYellowGreenState(
                            head.junction.signal, head.state
                        )
    finally:
        libsumo.close()
    result = {}
    for key, watch in watches.items():
        row: dict[str, Any] = {
            "approaches": {edge: meter.summarise() for edge, meter in watch.meters.items()}
        }
        if key in heads:
            head = heads[key]
            if problems := check_states(states[key], head.junction, head.plan, job.rules):
                raise SimulationError(f"Signal {key} broke the rules: {problems[:5]}")
            first, last = (moment - job.begin for moment in job.window)
            row["greens"] = [
                (phase, start - first, seconds)
                for phase, start, seconds in list_greens(states[key], head.junction)
                if first <= start < last
            ]
        result[key] = row
    write_json(folder / MEASURED, result)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
