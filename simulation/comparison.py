"""Compares the runs of a scenario with and without its closure, seed by seed."""

import math
import xml.etree.ElementTree as ET
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from simulation.aggregation import combine_edges
from simulation.closures import NOT_REACHED, NOT_STARTED, CaseFolder, ScenarioRunner, Times
from simulation.outputs import (
    find_longest_gridlock,
    read_edges,
    read_statistics,
    read_steps,
)
from simulation.scenarios import ClosedRoads, Scenario, describe_isolated
from simulation.state import read_json

# Two-sided 95% limits of Student's t distribution by degrees of freedom
T_LIMITS = (12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262)
FINISHED, UNFINISHED, WAITING = "finished", "unfinished", "never_entered"
OUTCOMES = (FINISHED, UNFINISHED, WAITING, NOT_STARTED, NOT_REACHED)
LISTED = 10
# Smaller changes are not listed as roads that gained or lost traffic.
FEWEST_VEHICLES = 10
# Smaller increases of an average queue are not listed.
SHORTEST_QUEUE_M = 1
SEGMENT_VALUES = ("vehicles", "speed_kmh", "standing")


def describe_difference(
    before: Sequence[float], after: Sequence[float], digits: int = 2
) -> dict[str, Any]:
    """Averages and standard deviations over the seeds, and whether the difference is clear.

    Both runs of a seed share their trips, so the differences by seed are compared with zero
    in a paired t-test. It assumes that these differences are roughly normally distributed.
    """
    rows = pd.DataFrame({"before": before, "after": after}, dtype=float).dropna()
    rows["change"] = rows["after"] - rows["before"]
    count = len(rows)

    def spread(name: str) -> dict[str, float | None]:
        if not count:
            return {"mean": None, "sd": None}
        deviation = float(rows[name].std()) if count > 1 else None
        return {
            "mean": round(float(rows[name].mean()), digits),
            "sd": None if deviation is None else round(deviation, digits),
        }

    clear = False
    if 1 < count <= len(T_LIMITS) + 1:
        limit = T_LIMITS[count - 2] * float(rows["change"].std()) / math.sqrt(count)
        clear = abs(float(rows["change"].mean())) > max(limit, 1e-9)
    return {
        "before": spread("before"),
        "after": spread("after"),
        "change": spread("change"),
        "clear": clear,
        "seeds": count,
    }


def read_journeys(path: Path) -> pd.DataFrame:
    """Times and distances of every trip that SUMO was given, by the number of the trip."""
    rows = {}
    for _, item in ET.iterparse(path):
        if item.tag != "tripinfo":
            continue
        get = item.attrib
        entered = float(get["depart"]) >= 0
        rows[int(get["id"])] = (
            entered,
            entered and float(get["arrival"]) >= 0,
            get.get("arrivalLane", "").rsplit("_", 1)[0],
            float(get["departDelay"]),
            float(get["duration"]) if entered else 0.0,
            float(get["timeLoss"]) if entered else 0.0,
            float(get["routeLength"]) if entered else 0.0,
        )
        item.clear()
    columns = ["entered", "arrived", "last_edge", "wait_s", "drive_s", "loss_s", "distance_m"]
    return pd.DataFrame.from_dict(rows, orient="index", columns=columns)


def judge_trips(
    trips: pd.DataFrame, journeys: pd.DataFrame, impossible: Mapping[int, str]
) -> pd.DataFrame:
    """The outcome of every trip. Trips that SUMO does not report count as never entered."""
    rows = trips[["depart", "vehicle", "destination"]].join(journeys)
    outcome = np.select(
        [rows["arrived"].eq(True), rows["entered"].eq(True)], [FINISHED, UNFINISHED], WAITING
    )
    rows["outcome"] = pd.Series(outcome, index=rows.index, dtype=object)
    elsewhere = rows["arrived"].eq(True) & (rows["last_edge"] != rows["destination"])
    rows.loc[elsewhere, "outcome"] = NOT_REACHED
    for number, reason in impossible.items():
        rows.loc[number, "outcome"] = reason
    rows["travel_s"] = rows["wait_s"] + rows["drive_s"]
    rows["delay_s"] = rows["wait_s"] + rows["loss_s"]
    return rows


def read_queues(path: Path, start: int, end: int) -> pd.Series:
    """Average queue in metres by edge from `start` to `end`, added up over its lanes."""
    totals: dict[str, float] = {}
    moments, second = 0, 0.0
    for event, item in ET.iterparse(path, events=("start", "end")):
        if event == "start" and item.tag == "data":
            second = float(item.attrib["timestep"])
            moments += start <= second < end
        elif event == "end" and item.tag == "lane":
            if start <= second < end:
                edge = item.attrib["id"].rsplit("_", 1)[0]
                length = float(item.attrib["queueing_length"])
                totals[edge] = totals.get(edge, 0.0) + length
        elif event == "end" and item.tag == "data":
            item.clear()
    return pd.Series(totals, dtype=float) / max(moments, 1)


@dataclass(frozen=True)
class CaseResult:
    """One run within the time window."""

    trips: pd.DataFrame
    segments: pd.DataFrame
    junctions: pd.Series
    problems: dict[str, int]


def read_case(
    runner: ScenarioRunner,
    folder: CaseFolder,
    trips: pd.DataFrame,
    impossible: Mapping[int, str],
    times: Times,
) -> CaseResult:
    matcher = runner.workflow.matcher
    first, last = times.window_start, times.window_end
    in_window = trips["depart"].between(first, last, inclusive="left")
    judged = judge_trips(trips, read_journeys(folder.journeys), impossible)[in_window]

    edges = read_edges(folder.edges)
    edges = edges[edges["minute"].between(first / 60, last / 60, inclusive="left")]
    rows = combine_edges(edges.assign(minute=0), runner.workflow.get_matches())
    # Several intervals of an edge became one, so the vehicles are added up again.
    counts = combine_edges(edges, runner.workflow.get_matches())
    rows = rows.set_index("segment_id")
    vehicles = counts.groupby("segment_id")["vehicles"].sum()
    segments = pd.DataFrame(
        {
            "vehicles": vehicles,
            "speed_kmh": 3.6 * rows["metres"] / rows["seconds"].where(rows["seconds"] > 0),
            "standing": rows["waiting_s"] / (last - first),
        }
    )

    queues: dict[int, float] = {}
    for edge, metres in read_queues(folder.queues, first, last).items():
        match = matcher.matches.get(edge)
        if match is None or match.segment is None:
            continue
        segment = matcher.segments[match.segment]
        junction = segment.start if match.backward else segment.end
        queues[junction] = queues.get(junction, 0.0) + metres
    statistics = read_statistics(folder.statistics)
    return CaseResult(
        judged,
        segments,
        pd.Series(queues, dtype=float),
        {
            "teleported": statistics["teleports"]["total"],
            "overlaps": statistics["collisions"],
            "gridlock_minutes": find_longest_gridlock(read_steps(folder.steps)),
        },
    )


def average_common(
    pairs: Sequence[tuple[CaseResult, CaseResult]],
    name: str,
    choose: Callable[[pd.DataFrame], pd.Series],
) -> dict[str, Any]:
    """Compare the average of the trips that are chosen in both runs of a seed."""
    before, after = [], []
    for baseline, closure in pairs:
        chosen = choose(baseline.trips) & choose(closure.trips)
        before.append(baseline.trips.loc[chosen, name].mean())
        after.append(closure.trips.loc[chosen, name].mean())
    return describe_difference(before, after)


def is_finished(trips: pd.DataFrame) -> pd.Series:
    return trips["outcome"] == FINISHED


def is_possible(trips: pd.DataFrame) -> pd.Series:
    return trips["outcome"].isin((FINISHED, UNFINISHED, WAITING)) & trips["travel_s"].notna()


def compare_figures(pairs: Sequence[tuple[CaseResult, CaseResult]]) -> dict[str, Any]:
    def compare(measure: Callable[[CaseResult], float], digits: int = 1) -> dict[str, Any]:
        return describe_difference(
            [measure(baseline) for baseline, _ in pairs],
            [measure(closure) for _, closure in pairs],
            digits,
        )

    outcomes = {
        outcome: compare(lambda case, wanted=outcome: (case.trips["outcome"] == wanted).sum())
        for outcome in OUTCOMES
    }
    return {
        # The same trips on both sides. Those that did not finish are missing here.
        "travel_s": average_common(pairs, "travel_s", is_finished),
        "delay_s": average_common(pairs, "delay_s", is_finished),
        "distance_m": average_common(pairs, "distance_m", is_finished),
        # Trips without an end count with the time until the end of the run.
        "travel_with_unfinished_s": average_common(pairs, "travel_s", is_possible),
        "queue_m": compare(lambda case: case.junctions.sum()),
        "standing": compare(lambda case: case.segments["standing"].sum()),
        "not_completed": compare(lambda case: (~is_finished(case.trips)).sum()),
        "trips": compare(lambda case: len(case.trips)),
        "compared_trips": compare(
            lambda case: next(
                (is_finished(a.trips) & is_finished(b.trips)).sum()
                for a, b in pairs
                if case is a or case is b
            )
        ),
        "outcomes": outcomes,
        "problems": {
            name: compare(lambda case, wanted=name: case.problems[wanted])
            for name in ("teleported", "overlaps", "gridlock_minutes")
        },
    }


def compare_segments(pairs: Sequence[tuple[CaseResult, CaseResult]]) -> pd.DataFrame:
    """Vehicles, speed and standing vehicles of every segment with traffic in any run."""
    numbers = sorted({n for pair in pairs for case in pair for n in case.segments.index})
    tables = [[case.segments.reindex(numbers) for case in pair] for pair in pairs]
    for pair in tables:
        for table in pair:
            for name in ("vehicles", "standing"):
                table[name] = table[name].fillna(0.0)
    rows = []
    for number in numbers:
        row: dict[str, Any] = {"segment_id": number}
        for name in SEGMENT_VALUES:
            found = describe_difference(
                [before.at[number, name] for before, _ in tables],
                [after.at[number, name] for _, after in tables],
            )
            if name == "speed_kmh":
                # A closed road has a speed before and none afterwards.
                for side, index in (("before", 0), ("after", 1)):
                    values = [pair[index].at[number, name] for pair in tables]
                    known = [value for value in values if not math.isnan(value)]
                    row[f"{name}_{side}"] = round(float(np.mean(known)), 1) if known else None
                continue
            row |= {f"{name}_{side}": found[side]["mean"] for side in ("before", "after")}
            row |= {f"{name}_change_sd": found["change"]["sd"], f"{name}_clear": found["clear"]}
        rows.append(row)
    return pd.DataFrame(rows)


def list_roads(segments: pd.DataFrame, closed: set[int]) -> dict[str, list[int]]:
    """Open roads with the largest clear changes in the number of vehicles."""
    rows = segments[segments["vehicles_clear"] & ~segments["segment_id"].isin(closed)]
    change = (rows["vehicles_after"] - rows["vehicles_before"]).set_axis(rows["segment_id"])
    change = change[change.abs() >= FEWEST_VEHICLES].sort_values(kind="stable")
    return {
        "gained": [int(n) for n in change[change > 0].index[::-1]],
        "lost": [int(n) for n in change[change < 0].index],
    }


def pick_roads(numbers: Sequence[int], runner: ScenarioRunner) -> list[int]:
    """At most one segment of each named road, so that one long road does not fill the list."""
    chosen, names = [], set()
    for number in numbers:
        name = runner.workflow.matcher.segments[number].name
        if name is None or name not in names:
            chosen.append(number)
            names.add(name)
        if len(chosen) == LISTED:
            break
    return chosen


def compare_junctions(
    pairs: Sequence[tuple[CaseResult, CaseResult]], runner: ScenarioRunner
) -> list[dict[str, Any]]:
    """The junctions at which the average queue grew the most, clear increases first."""
    study = runner.workflow.study
    places: dict[int, tuple[tuple[float, float], set[str]]] = {}
    for segment in study.segments:
        for junction, point in (
            (segment.start, segment.points[0]),
            (segment.end, segment.points[-1]),
        ):
            names = places.setdefault(junction, (point, set()))[1]
            if segment.name:
                names.add(segment.name)
    rows = []
    for junction in {n for pair in pairs for case in pair for n in case.junctions.index}:
        found = describe_difference(
            [before.junctions.get(junction, 0.0) for before, _ in pairs],
            [after.junctions.get(junction, 0.0) for _, after in pairs],
            1,
        )
        point, names = places[junction]
        rows.append(
            {
                "junction_id": int(junction),
                "roads": sorted(names),
                "longitude": round(float(point[0]), 6),
                "latitude": round(float(point[1]), 6),
                **found,
            }
        )
    return pick_junctions(rows)


def pick_junctions(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """The largest clear increases, then the largest uncertain ones.

    Each group has its own limit, so that large uncertain increases hide no clear one.
    """
    longer = [row for row in rows if row["change"]["mean"] >= SHORTEST_QUEUE_M]
    longer.sort(key=lambda row: (-row["change"]["mean"], row["junction_id"]))
    clear = [row for row in longer if row["clear"]]
    uncertain = [row for row in longer if not row["clear"]]
    return clear[:LISTED] + uncertain[:LISTED]


def compare_runs(
    runner: ScenarioRunner,
    scenario: Scenario,
    key: str,
    trips: Sequence[pd.DataFrame],
    impossible: Sequence[pd.Series],
    roads: ClosedRoads,
) -> tuple[dict[str, Any], pd.DataFrame]:
    """The figures of a finished scenario and one row for each road segment."""
    times = Times.of(scenario, runner.settings)
    pairs, seeds = [], []
    for seed, rows, reasons in zip(
        runner.settings.runs["seeds"], trips, impossible, strict=True
    ):
        folders = runner.get_baseline(scenario, seed), runner.get_case(key, seed)
        cases = (
            read_case(runner, folders[0], rows, {}, times),
            read_case(runner, folders[1], rows, dict(reasons), times),
        )
        pairs.append(cases)
        seeds.append(
            {
                "seed": seed,
                "trips": len(cases[0].trips),
                "not_completed_before": int((~is_finished(cases[0].trips)).sum()),
                "not_completed_after": int((~is_finished(cases[1].trips)).sum()),
                "wall_seconds": [read_json(f.result)["wall_seconds"] for f in folders],
            }
        )
    segments = compare_segments(pairs)
    matches = runner.workflow.matcher.matches
    closed = {matches[edge].segment for edge in roads.closed}
    listed = list_roads(segments, closed)
    ring = {matches[edge].segment for edge in runner.workflow.ring}
    hours = (times.window_end - times.window_start) / 3600
    on_ring = segments[segments["segment_id"].isin(ring)]["vehicles_before"]
    results = {
        "isolated": describe_isolated(runner.workflow.matcher, roads),
        "figures": compare_figures(pairs),
        "gained": pick_roads(listed["gained"], runner),
        "lost": pick_roads(listed["lost"], runner),
        "junctions": compare_junctions(pairs, runner),
        "seeds": seeds,
        "ring_vehicles_per_hour": round(float(on_ring.max() / hours)) if len(on_ring) else None,
    }
    return results, segments
