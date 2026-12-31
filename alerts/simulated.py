"""Finds unusual traffic on simulated days of Thrissur.

Days without incidents show what is normal. Every day comes from the simulation and none was
measured, so the results say how well incidents of the simulation are found and nothing about
real traffic.
"""

import hashlib
import itertools
import json
import logging
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np
import pandas as pd

from alerts import describe
from alerts.config import METHOD_VERSION, AlertPaths
from alerts.errors import AlertsError
from alerts.events import CONGESTION, DROP, Event, follow
from alerts.grouping import Group, group_events, list_pairs
from alerts.profiles import MAD_TO_SD
from data_pipeline.config import NetworkPaths
from data_pipeline.levels import CONGESTED_RATIO, LEVEL_LIMITS, get_levels
from forecasting.state import read_json, write_json

logger = logging.getLogger(__name__)

INTERVAL_MINUTES = 15


@dataclass(frozen=True)
class SimulatedSettings:
    """Chosen by judgement. The limits of the detector come from the normal days."""

    # Fewer vehicles say little about the speed of a road, as on the City Traffic page.
    few_vehicles: int = 5
    # The share of the free-flow speed varies by at least this much from day to day.
    least_spread: float = 0.05
    # A lost share of the normal speed within 30 minutes that counts as sudden
    fall: float = 0.2
    # On a normal day, this many alerts are accepted for the whole area. All of them are false.
    accepted_alerts: float = 2.0
    # Limits that are compared on normal days
    deviations: tuple[float, ...] = (3, 6)
    losses: tuple[float, ...] = (0.2, 0.3, 0.4)
    fluctuations: tuple[float, ...] = (0, 0.002, 0.005, 0.01)
    intervals: tuple[int, ...] = (1, 2)
    usual_congestion: float = 0.1
    # An alert belongs to an incident up to this long after its end, on the same road or one
    # that meets it.
    grace_minutes: int = 30
    # Artificial slowdowns on copies of the normal days, to compare the limits
    slowdowns: int = 270
    slowdown_losses: tuple[float, ...] = (0.3, 0.5, 0.7)
    slowdown_intervals: tuple[int, ...] = (1, 2, 4)
    subsets: int = 3
    day_counts: tuple[int, ...] = (3, 5, 7)
    seed: int = 42


@dataclass(frozen=True)
class Days:
    """Tables with one entry for each day, interval and road segment."""

    seeds: list[int]
    minutes: np.ndarray
    segments: np.ndarray
    ratio: np.ndarray  # Share of the free-flow speed, empty with too few vehicles
    speed: np.ndarray

    def choose(self, days: Sequence[int]) -> "Days":
        chosen = list(days)
        seeds = [self.seeds[day] for day in chosen]
        return Days(
            seeds, self.minutes, self.segments, self.ratio[chosen], self.speed[chosen]
        )


def arrange(rows: pd.DataFrame, few_vehicles: int, segments: np.ndarray | None = None) -> Days:
    seeds = sorted(int(seed) for seed in rows["seed"].unique())
    minutes = np.sort(rows["minute"].unique())
    if segments is None:
        segments = np.sort(rows["segment_id"].unique())
    index = pd.MultiIndex.from_product(
        [seeds, minutes, segments], names=["seed", "minute", "segment_id"]
    )
    table = rows.set_index(["seed", "minute", "segment_id"]).reindex(index)
    enough = table["vehicles"] >= few_vehicles
    shape = len(seeds), len(minutes), len(segments)
    ratio, speed = (
        table[name].where(enough).to_numpy(np.float32).reshape(shape)
        for name in ("speed_ratio", "speed_kmh")
    )
    return Days(seeds, minutes, segments, ratio, speed)


@dataclass(frozen=True)
class Normal:
    """What is normal by interval and road segment."""

    median: np.ndarray
    spread: np.ndarray
    low: np.ndarray
    congested: np.ndarray
    # Sorted shares of the normal speed of each road, over all days and intervals. Short roads
    # at signals and stops fluctuate far more than others.
    shares: np.ndarray

    def get_lowest(self, quantile: float) -> np.ndarray:
        """The share of the normal speed that is hardly ever lower on each road."""
        known = np.isfinite(self.shares).sum(axis=0)
        row = np.floor(quantile * np.maximum(known - 1, 0)).astype(int)
        return self.shares[row, np.arange(self.shares.shape[1])]


def learn_normal(days: Days, settings: SimulatedSettings) -> Normal:
    """Use the interval before and after as well, because there are only a few days."""
    count, intervals, segments = days.ratio.shape
    padded = np.full((count, intervals + 2, segments), np.nan, dtype=np.float32)
    padded[:, 1:-1] = days.ratio
    values = np.concatenate([padded[:, :-2], padded[:, 1:-1], padded[:, 2:]])
    # Half of the days must have enough vehicles.
    enough = np.isfinite(values).sum(axis=0) >= 1.5 * count
    values = np.where(enough, values, np.nan)
    median, spread, low = (np.full((intervals, segments), np.nan) for _ in range(3))
    median[enough] = np.nanmedian(values[:, enough], axis=0)
    distance = np.abs(values[:, enough] - median[enough])
    spread[enough] = np.maximum(
        MAD_TO_SD * np.nanmedian(distance, axis=0), settings.least_spread
    )
    low[enough] = np.nanmin(values[:, enough], axis=0)
    known = np.maximum(np.isfinite(values).sum(axis=0), 1)
    congested = np.where(enough, (values < CONGESTED_RATIO).sum(axis=0) / known, np.nan)
    # Empty values are sorted to the end.
    shares = np.sort((days.ratio / median).reshape(-1, segments), axis=0)
    return Normal(median, spread, low, congested, shares)


@dataclass(frozen=True)
class Limits:
    deviation: float  # Distance from the normal speed in units of its usual spread
    loss: float  # Share of the normal speed that is lost
    fluctuation: float  # Share of the normal intervals of a road that may be as slow
    intervals: int  # Unusual intervals in a row


def find_events(
    ratio: np.ndarray, normal: Normal, limits: Limits, settings: SimulatedSettings
) -> list[Event]:
    """Alerts of one day. Each interval is judged with itself and those before it."""
    share = ratio / normal.median
    slow = (
        (ratio < LEVEL_LIMITS[-1])
        & (normal.median - ratio >= limits.deviation * normal.spread)
        & (share <= 1 - limits.loss)
        & (share <= normal.get_lowest(limits.fluctuation))
    )
    before = np.full((2, *share.shape), -np.inf)
    before[0, 1:], before[1, 2:] = share[:-1], share[:-2]
    fastest = np.fmax(before[0], before[1])
    drop = slow & (np.minimum(fastest, 1) - share >= settings.fall)
    unusual = (
        slow & (ratio < CONGESTED_RATIO) & (normal.congested <= settings.usual_congestion)
    )
    events = []
    for column, start, detected, end in follow(drop | unusual, slow, limits.intervals, 1):
        kind = DROP if drop[start : detected + 1, column].any() else CONGESTION
        events.append(Event(column, kind, start, detected, end))
    return events


# Roads


@dataclass(frozen=True)
class Roads:
    names: dict[int, str]
    places: dict[int, tuple[float, float]]  # Longitude and latitude of the middle
    ends: dict[int, tuple[int, int]]

    def list_pairs(self, segments: np.ndarray) -> set[tuple[int, int]]:
        """Columns of roads that meet at a junction."""
        at_junction: dict[int, list[int]] = {}
        for column, segment in enumerate(segments):
            for junction in self.ends[int(segment)]:
                at_junction.setdefault(junction, []).append(column)
        pairs = list_pairs(np.full((len(segments), 1), -1))
        for columns in at_junction.values():
            pairs |= set(itertools.permutations(columns, 2))
        return pairs


def read_middle(path: str) -> tuple[float, float]:
    """The point halfway along a line in the hexadecimal format of PostGIS.

    After the byte order, the type, the reference system and the number of points, the line
    has two numbers for each point.
    """
    points = np.frombuffer(bytes.fromhex(path), dtype="<f8", offset=13).reshape(-1, 2)
    steps = np.hypot(*np.diff(points, axis=0).T)
    along = np.concatenate([[0], np.cumsum(steps)])
    half = along[-1] / 2
    return tuple(float(np.interp(half, along, points[:, axis])) for axis in (0, 1))


def read_roads(paths: NetworkPaths, segments: np.ndarray) -> Roads:
    columns = ["id", "name", "start_id", "end_id", "path"]
    table = pd.read_parquet(paths.segments, columns=columns).set_index("id")
    if missing := set(map(int, segments)) - set(table.index):
        raise AlertsError(f"{len(missing)} simulated roads are not in the road network")
    table = table.loc[segments]
    return Roads(
        names={int(n): v if isinstance(v, str) and v else "" for n, v in table["name"].items()},
        places={int(number): read_middle(path) for number, path in table["path"].items()},
        ends={int(r.Index): (int(r.start_id), int(r.end_id)) for r in table.itertuples()},
    )


# Evaluation


type Baselines = dict[int, list[Normal]]


def count_false_alerts(
    days: Days,
    limits: Limits,
    pairs: set[tuple[int, int]],
    settings: SimulatedSettings,
    baselines: Baselines,
) -> list[float]:
    """Alerts of each normal day, judged by other normal days. All of them are false."""

    def count(day: int, normal: Normal) -> int:
        events = find_events(days.ratio[day], normal, limits, settings)
        return len(group_events(events, pairs, INTERVAL_MINUTES, INTERVAL_MINUTES))

    return [
        float(np.mean([count(day, normal) for normal in profiles]))
        for day, profiles in baselines.items()
    ]


def leave_out(days: Days, settings: SimulatedSettings) -> Baselines:
    """What is normal for each day according to all others."""
    numbers = range(len(days.seeds))
    return {
        day: [learn_normal(days.choose([n for n in numbers if n != day]), settings)]
        for day in numbers
    }


@dataclass(frozen=True)
class Slowdown:
    day: int
    row: int
    column: int
    loss: float
    intervals: int


def draw_slowdowns(
    days: Days, baselines: Baselines, settings: SimulatedSettings
) -> list[Slowdown]:
    """Artificial slowdowns at random places, with every size and length equally often."""
    rng = np.random.default_rng(settings.seed)
    combinations = list(itertools.product(settings.slowdown_losses, settings.slowdown_intervals))
    drawn = []
    for day, (normal, *_) in baselines.items():
        known = np.isfinite(days.ratio[day]) & np.isfinite(normal.median)
        known[-max(settings.slowdown_intervals) :] = False
        places = np.argwhere(known)
        chosen = places[rng.permutation(len(places))[: settings.slowdowns]]
        for number, (row, column) in enumerate(chosen):
            loss, intervals = combinations[number % len(combinations)]
            drawn.append(Slowdown(day, int(row), int(column), loss, intervals))
    return drawn


def find_slowdowns(
    days: Days,
    slowdowns: Sequence[Slowdown],
    limits: Limits,
    settings: SimulatedSettings,
    baselines: Baselines,
) -> float:
    """Share of the artificial slowdowns with an alert at their road and time."""
    found = 0
    for day, (normal, *_) in baselines.items():
        own = [slowdown for slowdown in slowdowns if slowdown.day == day]
        ratio = days.ratio[day].copy()
        for slowdown in own:
            rows = slice(slowdown.row, slowdown.row + slowdown.intervals)
            ratio[rows, slowdown.column] *= 1 - slowdown.loss
        detected: dict[int, list[int]] = {}
        for event in find_events(ratio, normal, limits, settings):
            detected.setdefault(event.column, []).append(event.detected)
        found += sum(
            any(
                slowdown.row <= row <= slowdown.row + slowdown.intervals
                for row in detected.get(slowdown.column, ())
            )
            for slowdown in own
        )
    return found / max(len(slowdowns), 1)


def choose_limits(
    days: Days, pairs: set[tuple[int, int]], settings: SimulatedSettings
) -> tuple[Limits, list[dict[str, Any]]]:
    """Take the limits that find most artificial slowdowns with few false alerts.

    Only normal days are used. The days with incidents play no part in the choice.
    """
    baselines = leave_out(days, settings)
    slowdowns = draw_slowdowns(days, baselines, settings)
    rows = []
    for values in itertools.product(
        settings.deviations, settings.losses, settings.fluctuations, settings.intervals
    ):
        limits = Limits(*values)
        rate = float(np.mean(count_false_alerts(days, limits, pairs, settings, baselines)))
        if rate > settings.accepted_alerts:
            continue
        found = find_slowdowns(days, slowdowns, limits, settings, baselines)
        rows.append(
            {
                **asdict(limits),
                "false_alerts_per_day": round(rate, 2),
                "slowdowns_found": round(found, 4),
            }
        )
    if not rows:
        raise AlertsError("No limits keep the false alerts of normal days within the target")
    rows.sort(key=lambda row: (-row["slowdowns_found"], row["false_alerts_per_day"]))
    return Limits(**{name: rows[0][name] for name in Limits.__dataclass_fields__}), rows


def check_days(
    days: Days, limits: Limits, pairs: set[tuple[int, int]], settings: SimulatedSettings
) -> list[dict[str, float]]:
    """False alerts on a normal day by the number of other days that define what is normal."""
    rng = np.random.default_rng(settings.seed)
    total = len(days.seeds)
    rows = []
    for size in sorted({*(n for n in settings.day_counts if n < total - 1), total - 1}):
        baselines: Baselines = {}
        for day in range(total):
            others = [number for number in range(total) if number != day]
            draws = 1 if size == len(others) else settings.subsets
            baselines[day] = [
                learn_normal(days.choose(sorted(rng.permutation(others)[:size])), settings)
                for _ in range(draws)
            ]
        counts = count_false_alerts(days, limits, pairs, settings, baselines)
        rows.append(
            {
                "days": size,
                "false_alerts_per_day": round(float(np.mean(counts)), 2),
                "standard_error": round(float(np.std(counts, ddof=1) / total**0.5), 2),
            }
        )
    return rows


def match_incident(
    incident: dict[str, Any],
    groups: Sequence[Group],
    days: Days,
    near: set[tuple[int, int]],
    settings: SimulatedSettings,
) -> dict[str, Any]:
    """Look for the first alert at the place and time of an incident."""
    column = int(np.searchsorted(days.segments, incident["segment_id"]))
    first = days.minutes[0]
    found = []
    for number, group in enumerate(groups):
        for event in group.events:
            detected = int(first + (event.detected + 1) * INTERVAL_MINUTES)
            begins = int(first + event.start * INTERVAL_MINUTES)
            in_time = (
                detected > incident["start"]
                and begins < incident["end"] + settings.grace_minutes
            )
            if in_time and (column, event.column) in near:
                found.append((detected, event.column != column, number))
    if not found:
        return {**incident, "found": False, "group": None}
    detected, elsewhere, number = min(found)
    return {
        **incident,
        "found": True,
        "delay_minutes": detected - incident["start"],
        "at_the_road": any(not other for _, other, _ in found),
        "group": number,
        "groups": sorted({number for _, _, number in found}),
    }


def measure_effect(
    incident: dict[str, Any], day: np.ndarray, normal: Normal, days: Days
) -> dict[str, float | None]:
    """How slow the road was during the incident, whether or not it raised an alert."""
    column = int(np.searchsorted(days.segments, incident["segment_id"]))
    rows = (days.minutes + INTERVAL_MINUTES > incident["start"]) & (
        days.minutes < incident["end"]
    )
    actual, usual = day[rows, column], normal.median[rows, column]
    known = np.isfinite(actual) & np.isfinite(usual)
    if not known.any():
        return {"lowest_share_of_normal": None}
    return {"lowest_share_of_normal": round(float((actual / usual)[known].min()), 3)}


# Alerts


def describe_group(
    group: Group,
    seed: int,
    ratio: np.ndarray,
    speed: np.ndarray,
    normal: Normal,
    days: Days,
    roads: Roads,
) -> dict[str, Any]:
    first = group.first
    column, segment = first.column, int(days.segments[first.column])
    # The speed at the same ratio, as each road has one free-flow speed.
    known = np.isfinite(ratio[:, column]) & (ratio[:, column] > 0)
    free_flow = float(np.median(speed[known, column] / ratio[known, column]))

    def get_minute(row: int) -> int:
        return int(days.minutes[0] + row * INTERVAL_MINUTES)

    now = float(speed[first.detected, column])
    usual = float(normal.median[first.detected, column]) * free_flow
    if group.kind == DROP:
        earlier = speed[max(first.start - 2, 0) : first.detected, column]
        reason = (
            f"The speed fell from {np.nanmax(earlier):.0f} to {now:.0f} km/h within "
            f"{(first.detected - max(first.start - 2, 0)) * INTERVAL_MINUTES} minutes. At this "
            f"time, {usual:.0f} km/h is normal on simulated days."
        )
    else:
        share = float(normal.congested[first.detected, column])
        reason = (
            f"Traffic was congested at {now:.0f} km/h, where {usual:.0f} km/h is normal. At "
            f"this time, the road was {describe.tell_usual(share)} on normal simulated days."
        )
    columns = group.columns
    levels = [get_levels(ratio[e.start : e.end, e.column], 1.0) for e in group.events]
    lowest = first.start + int(np.nanargmin(ratio[first.start : first.end, column]))
    return {
        "key": f"{group.kind}:{seed}:{segment}:{get_minute(first.start)}",
        "kind": group.kind,
        "severity": describe.rate_traffic(levels, INTERVAL_MINUTES),
        "level": describe.get_worst_level(levels),
        "simulated_day": seed,
        "start_minute": get_minute(group.start),
        "detected_minute": get_minute(first.detected + 1),
        "end_minute": get_minute(group.end),
        "roads": [
            {
                "id": int(days.segments[event.column]),
                "name": roads.names[int(days.segments[event.column])],
                "start_minute": get_minute(event.start),
                "end_minute": get_minute(event.end),
            }
            for event in group.events
        ],
        "location": roads.places[segment],
        "reason": describe.add_places(
            reason,
            len(columns) - 1,
            "road that meets it was unusually slow",
            "connected roads were unusually slow",
        ),
        "figures": {
            "places": len(columns),
            "duration_minutes": (group.end - group.start) * INTERVAL_MINUTES,
            "free_flow_kmh": round(free_flow, 1),
            "lowest_speed_kmh": round(float(speed[lowest, column]), 1),
            "normal_speed_kmh": round(float(normal.median[lowest, column]) * free_flow, 1),
        },
        "series": describe.build_series(
            minutes=[int(minute) for minute in days.minutes],
            actual_kmh=speed[:, column],
            normal_kmh=normal.median[:, column] * free_flow,
            normal_low_kmh=normal.low[:, column] * free_flow,
        ),
    }


def evaluate(
    normal_rows: pd.DataFrame,
    incident_rows: pd.DataFrame,
    summary: dict[str, Any],
    roads: Roads | None = None,
    network_paths: NetworkPaths | None = None,
    settings: SimulatedSettings | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return the evaluation and the alerts of the days with incidents."""
    settings = settings or SimulatedSettings()
    normal_days = arrange(normal_rows, settings.few_vehicles)
    incident_days = arrange(incident_rows, settings.few_vehicles, normal_days.segments)
    if set(normal_days.seeds) & set(incident_days.seeds):
        raise AlertsError("A day with incidents must not be part of the normal days")
    roads = roads or read_roads(network_paths or NetworkPaths(), normal_days.segments)
    pairs = roads.list_pairs(normal_days.segments)

    limits, compared = choose_limits(normal_days, pairs, settings)
    normal = learn_normal(normal_days, settings)
    alerts, incidents, days = [], [], []
    for number, seed in enumerate(incident_days.seeds):
        ratio, speed = incident_days.ratio[number], incident_days.speed[number]
        events = find_events(ratio, normal, limits, settings)
        groups = group_events(events, pairs, INTERVAL_MINUTES, INTERVAL_MINUTES)
        outcomes = [
            match_incident(incident, groups, incident_days, pairs, settings)
            | measure_effect(incident, ratio, normal, incident_days)
            for incident in summary["incident_days"][str(seed)]
        ]
        matched = {n for outcome in outcomes for n in outcome.get("groups", ())}
        incidents += [{"day": seed, **outcome} for outcome in outcomes]
        days.append(
            {
                "day": seed,
                "alerts": len(groups),
                "matching": len(matched),
                "false": len(groups) - len(matched),
            }
        )
        alerts += [
            describe_group(group, seed, ratio, speed, normal, incident_days, roads)
            for group in groups
        ]
    content = json.dumps(
        [summary["version"], normal_days.seeds, asdict(settings), asdict(limits), METHOD_VERSION]
    )
    version = hashlib.sha256(content.encode()).hexdigest()[:12]
    results = {
        "version": version,
        "simulation_version": summary["version"],
        "settings": asdict(settings),
        "limits": asdict(limits),
        "compared": compared,
        "normal_days": len(normal_days.seeds),
        "days_needed": check_days(normal_days, limits, pairs, settings),
        "incidents": incidents,
        "found": sum(outcome["found"] for outcome in incidents),
        "missed": sum(not outcome["found"] for outcome in incidents),
        "false": sum(day["false"] for day in days),
        "days": days,
        "runs": summary.get("runs", []),
    }
    listed = {
        "version": version,
        "simulation_version": summary["version"],
        "method": "rules",
        "limits": asdict(limits),
        "normal_days": len(normal_days.seeds),
        "days": incident_days.seeds,
        "alerts": alerts,
    }
    return results, listed


def run_simulated(paths: AlertPaths) -> dict[str, Any]:
    from simulation.config import SimulationPaths
    from simulation.errors import SimulationError
    from simulation.state import read_json as read_simulated

    source = SimulationPaths()
    try:
        summary = read_simulated(source.days_summary)
        weekday = read_simulated(source.summary)
    except SimulationError:
        raise AlertsError(
            "There are no simulated days. Run `python -m simulation days` first"
        ) from None
    if summary["version"] != weekday["version"]:
        raise AlertsError(
            "The simulated days belong to other roads than the simulated weekday. Run "
            "`python -m simulation days` again"
        )
    results, listed = evaluate(
        pd.read_parquet(source.normal_days), pd.read_parquet(source.incident_days), summary
    )
    write_json(paths.simulated_results, results)
    write_json(paths.simulated, listed)
    logger.info(
        "%(found)d incidents found, %(missed)d missed, %(false)d other alerts", results
    )
    return results


def read_results(paths: AlertPaths) -> dict[str, Any]:
    if not paths.simulated_results.exists():
        raise AlertsError("Run the simulated command first")
    return read_json(paths.simulated_results)
