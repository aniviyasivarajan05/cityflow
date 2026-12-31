"""Finds unusual traffic in the replayed readings of the Bay Area.

The normal speeds and the forest are learned from the training period, all limits are chosen on
the validation period, and the test period is used once.
"""

import hashlib
import itertools
import json
import logging
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from functools import cached_property
from typing import Any

import numpy as np
import pandas as pd
from joblib import Parallel, delayed

from alerts import describe
from alerts.artificial import (
    FAULT_LENGTHS_MINUTES,
    LENGTHS_MINUTES,
    SHAPES,
    SIZES,
    ArtificialEvent,
    Outcome,
    add_events,
    add_faults,
    draw_events,
    draw_faults,
    judge_events,
    summarise_outcomes,
)
from alerts.config import METHOD_VERSION, METHODS, AlertPaths, Settings
from alerts.errors import AlertsError
from alerts.events import DROP, MISSING, TRAFFIC_KINDS, Event, find_faults, find_traffic_events
from alerts.grouping import Group, group_events, list_pairs, measure_neighbours
from alerts.indicators import BEFORE_READINGS, Indicators, build_indicators
from alerts.methods import Forest, Limits, flag
from alerts.profiles import (
    DAY_TYPE_LABELS,
    SCHEMES,
    Profile,
    get_day_types,
    learn_profile,
    measure_fit,
)
from alerts.readings import Stream, build_stream, judge_readings
from data_pipeline.config import Rules
from data_pipeline.dataset import INTERVAL_MINUTES, READINGS_PER_DAY, READINGS_PER_HOUR
from data_pipeline.levels import get_levels
from forecasting.datasets import Panel
from forecasting.state import read_json, write_json

logger = logging.getLogger(__name__)

# Weeks of the training period from which the forest takes its sample
LEARNING_WEEKS = 6
# Seeds of the artificial events. Those of the test period are never used before the test.
VALIDATION_SEED, TEST_SEED = 1_000, 2_000
BUDGETS = (0.05, 0.1, 0.15, 0.2)
WORKERS = 6
# A chart shows an hour before and after an alert and at most two days.
CHART_READINGS = READINGS_PER_HOUR
LONGEST_CHART = 2 * READINGS_PER_DAY


@dataclass(frozen=True)
class Grid:
    """Limits that are compared on the validation period."""

    deviation: tuple[float, ...] = (3, 4, 6, 8)
    fall: tuple[float, ...] = (0.2, 0.3, 0.4, 0.6)
    usual_congestion: tuple[float, ...] = (0.01, 0.02, 0.05)
    readings: tuple[int, ...] = (2, 3, 4)
    # Shares of the slow readings that have a lower score of the forest
    forest_scores: tuple[float, ...] = (0.6, 0.7, 0.8, 0.85, 0.9, 0.95)
    needed_scores: tuple[float, ...] = (0.2, 0.5)
    alone_scores: tuple[float, ...] = (0.95, 0.98)

    def list_limits(self, scores: np.ndarray) -> list[Limits]:
        def pick(shares: Sequence[float]) -> list[float]:
            return [float(value) for value in np.quantile(scores, shares)]

        rules = [
            Limits("rules", *values[:3], readings=values[3])
            for values in itertools.product(
                self.deviation, self.fall, self.usual_congestion, self.readings
            )
        ]
        forest = [
            Limits("forest", score=score, readings=readings)
            for score in pick(self.forest_scores)
            for readings in self.readings
        ]
        combined = [
            limits.but(method="combined", score=score, either=either)
            for either, shares in ((False, self.needed_scores), (True, self.alone_scores))
            for score in pick(shares)
            for limits in rules
        ]
        return rules + forest + combined


@dataclass(frozen=True)
class Trial:
    """One period without and with artificial events."""

    offset: int
    events: list[ArtificialEvent]
    plain: Indicators
    changed: Indicators
    plain_scores: np.ndarray
    changed_scores: np.ndarray

    @property
    def sensor_days(self) -> float:
        return float(np.isfinite(self.plain.deviation).sum() / READINGS_PER_DAY)


def detect(
    values: Indicators, scores: np.ndarray, limits: Limits, settings: Settings, offset: int
) -> list[Event]:
    flags = flag(values, limits, scores)
    return find_traffic_events(flags, limits.readings, settings.quiet_readings, offset)


def try_limits(
    trials: Sequence[Trial], limits: Limits, settings: Settings, most: float = np.inf
) -> dict[str, Any] | None:
    """Measure alerts without and events found with these limits. None above `most` alerts."""
    # Copies of the same period have the same readings without events.
    original = detect(trials[0].plain, trials[0].plain_scores, limits, settings, trials[0].offset)
    rate = len(original) / trials[0].sensor_days
    if rate > most:
        return None
    outcomes: list[Outcome] = []
    unclear = 0
    for trial in trials:
        found = detect(trial.changed, trial.changed_scores, limits, settings, trial.offset)
        judged, left_out = judge_events(trial.events, found, original)
        outcomes += judged
        unclear += left_out
    return {
        "alerts": original,
        "alerts_per_sensor_day": rate,
        "outcomes": outcomes,
        "unclear": unclear,
    }


def describe_limits(limits: Limits) -> dict[str, Any]:
    values = asdict(limits)
    values["score"] = None if not np.isfinite(limits.score) else round(limits.score, 6)
    return values


def read_limits(values: dict[str, Any]) -> Limits:
    score = -np.inf if values["score"] is None else values["score"]
    return Limits(**{**values, "score": score})


class Historical:
    def __init__(
        self,
        load: Callable[[], tuple[Panel, np.ndarray]],
        settings: Settings | None = None,
        paths: AlertPaths | None = None,
        grid: Grid | None = None,
        workers: int = WORKERS,
    ) -> None:
        self.settings, self.paths = settings or Settings(), paths or AlertPaths()
        self.grid, self.workers = grid or Grid(), workers
        self.panel, self.source_mph = load()
        self.stream: Stream = build_stream(self.panel, self.source_mph)

    # Learning, on the training period only

    @cached_property
    def fits(self) -> dict[str, dict[str, float]]:
        """How well each division into types of day describes the validation period."""
        return {
            scheme: measure_fit(self.profiles[scheme], self.panel, "validation")
            for scheme in SCHEMES
        }

    @cached_property
    def profiles(self) -> dict[str, Profile]:
        return {scheme: learn_profile(self.panel, scheme) for scheme in SCHEMES}

    @cached_property
    def profile(self) -> Profile:
        return self.profiles[
            min(SCHEMES, key=lambda scheme: self.fits[scheme]["mean_distance_kmh"])
        ]

    @cached_property
    def forest(self) -> Forest:
        start, end = self.stream.periods["train"]
        week = 7 * READINGS_PER_DAY
        firsts = np.linspace(start + READINGS_PER_HOUR, end - week, LEARNING_WEEKS).astype(int)
        parts = [
            build_indicators(self.stream, self.profile, int(first), int(first) + week)
            for first in firsts
        ]
        return Forest.learn(parts, self.settings)

    @cached_property
    def pairs(self) -> set[tuple[int, int]]:
        return list_pairs(self.stream.network.upstream, self.stream.network.downstream)

    def build_trials(self, period: str, seed: int) -> list[Trial]:
        start, end = self.stream.periods[period]
        plain = build_indicators(self.stream, self.profile, start, end)
        plain_scores = self.forest.score(plain)
        known = np.zeros(self.stream.speed.shape, dtype=bool)
        known[start:end] = np.isfinite(plain.deviation)
        hours = self.settings.first_hour, self.settings.last_hour
        trials = []
        for copy in range(self.settings.copies):
            events = draw_events(self.stream, known, (start, end), seed + copy, hours)
            speed = add_events(self.stream.speed, events)
            changed = build_indicators(self.stream, self.profile, start, end, speed)
            trials.append(
                Trial(start, events, plain, changed, plain_scores, self.forest.score(changed))
            )
        return trials

    # Checks

    def audit(self) -> dict[str, bool]:
        """Check on the real data that neither profiles nor alerts use later readings."""
        rng = np.random.default_rng(self.settings.seed)
        end = self.stream.periods["train"][1]
        speed = self.panel.speed.copy()
        speed[end:] = rng.uniform(5, 130, speed[end:].shape)
        other = learn_profile(self.panel.with_speed(speed), self.profile.scheme)
        same = all(
            np.array_equal(getattr(other, name), getattr(self.profile, name), equal_nan=True)
            for name in ("median", "spread", "low", "congested", "free_flow")
        )

        start = self.stream.periods["validation"][0]
        middle = start + READINGS_PER_DAY
        source = self.source_mph[: middle + READINGS_PER_DAY // 2].copy()
        source[middle:] = rng.uniform(5, 80, source[middle:].shape)
        changed = judge_readings(source, self.stream.calendar.hour[: len(source)], Rules())
        stream = replace(self.stream, speed=changed[0])
        before = build_indicators(self.stream, self.profile, start, middle)
        after = build_indicators(stream, self.profile, start, middle)
        causal = all(
            np.array_equal(getattr(before, name), getattr(after, name), equal_nan=True)
            for name in before.__dataclass_fields__
        ) and np.array_equal(changed[2][:middle], self.stream.stuck[:middle])
        result = {"profiles_use_training_only": same, "indicators_ignore_the_future": causal}
        if not all(result.values()):
            raise AlertsError(f"A leakage check failed: {result}")
        return result

    # Choice on the validation period

    def choose(self) -> dict[str, Any]:
        """Compare all limits on the validation period and keep the best of each method."""
        checks = self.audit()
        trials = self.build_trials("validation", VALIDATION_SEED)
        scores = trials[0].plain_scores
        options = self.grid.list_limits(scores[np.isfinite(scores)])
        most = max(*BUDGETS, self.settings.alert_budget)

        def measure(part: list[Limits]) -> list[dict[str, Any]]:
            rows = []
            for limits in part:
                if (result := try_limits(trials, limits, self.settings, most)) is not None:
                    rows.append(
                        {
                            "limits": describe_limits(limits),
                            "alerts_per_sensor_day": round(result["alerts_per_sensor_day"], 4),
                            **summarise_outcomes(result["outcomes"]),
                        }
                    )
            return rows

        size = max(len(options) // (8 * self.workers), 1)
        parts = [options[first : first + size] for first in range(0, len(options), size)]
        if self.workers > 1:
            results = Parallel(self.workers)(delayed(measure)(part) for part in parts)
        else:
            results = [measure(part) for part in parts]
        rows = [row for part in results for row in part]

        def find_best(method: str, budget: float) -> dict[str, Any] | None:
            suitable = [
                row
                for row in rows
                if row["limits"]["method"] == method and row["alerts_per_sensor_day"] <= budget
            ]
            # Of equally good limits, the ones with fewer alerts are better.
            return max(
                suitable,
                key=lambda row: (row["share_found"], -row["alerts_per_sensor_day"]),
                default=None,
            )

        best = {name: find_best(name, self.settings.alert_budget) for name in METHODS}
        if missing := [name for name, row in best.items() if row is None]:
            raise AlertsError(f"No limits of {', '.join(missing)} stay within the alert budget")
        # The first method is the simplest.
        selected = METHODS[0]
        for name in METHODS[1:]:
            gain = best[name]["share_found"] - best[selected]["share_found"]
            selected = name if gain >= self.settings.least_gain else selected
        limits = read_limits(best[selected]["limits"])
        original = detect(
            trials[0].plain, scores, limits, self.settings, trials[0].offset
        )
        result = {
            "data_version": self.stream.version,
            "settings": self.settings.to_dict(),
            "method_version": METHOD_VERSION,
            "checks": checks,
            "day_types": {"chosen": self.profile.scheme, "fits": self.fits},
            "compared": len(options),
            "methods": best,
            "selected": selected,
            "budgets": {
                str(budget): {name: find_best(name, budget) for name in METHODS}
                for budget in BUDGETS
            },
            "neighbours": measure_neighbours(
                original,
                self.pairs,
                len(self.stream.network.sensor_ids),
                self.settings.group_minutes,
                self.settings.seed,
            ),
            "chosen_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        write_json(self.paths.choice, result)
        return result

    def read_choice(self) -> dict[str, Any]:
        if not self.paths.choice.exists():
            raise AlertsError("Run the choose command first")
        choice = read_json(self.paths.choice)
        known = (choice["data_version"], choice["settings"], choice["method_version"])
        if known != (self.stream.version, self.settings.to_dict(), METHOD_VERSION):
            raise AlertsError(
                "The data or the settings have changed. Run the choose command again"
            )
        return choice

    # Test, once

    def test(self, allow_retest: bool = False) -> dict[str, Any]:
        choice = self.read_choice()
        past = read_json(self.paths.test_log) if self.paths.test_log.exists() else []
        if any(row["data_version"] == self.stream.version for row in past) and not allow_retest:
            raise AlertsError(
                "The detection was already evaluated on this test period. Changes made after "
                "seeing test results bias them. Use --allow-retest to continue"
            )
        entry = {
            "data_version": self.stream.version,
            "selected": choice["selected"],
            "limits": choice["methods"][choice["selected"]]["limits"],
            "evaluated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        write_json(self.paths.test_log, [*past, entry])
        trials = self.build_trials("test", TEST_SEED)
        result = {
            **entry,
            "sensor_days": round(trials[0].sensor_days, 1),
            "events": sum(len(trial.events) for trial in trials),
            "methods": {
                name: self.evaluate(trials, read_limits(choice["methods"][name]["limits"]))
                for name in METHODS
            },
            "faults": self.evaluate_faults(),
        }
        write_json(self.paths.test, result)
        return result

    def evaluate(self, trials: Sequence[Trial], limits: Limits) -> dict[str, Any]:
        result = try_limits(trials, limits, self.settings)
        assert result is not None
        outcomes, original = result["outcomes"], result["alerts"]
        days = (trials[0].plain.speed.shape[0]) / READINGS_PER_DAY
        groups = group_events(original, self.pairs, self.settings.group_minutes)

        def split(name: str, values: Sequence[Any]) -> dict[str, Any]:
            return {
                str(value): summarise_outcomes(
                    [o for o in outcomes if getattr(o.event, name) == value]
                )
                for value in values
            }

        return {
            "alerts": len(original),
            "alerts_per_sensor_day": round(result["alerts_per_sensor_day"], 4),
            "drops": sum(event.kind == DROP for event in original),
            "groups": len(groups),
            "groups_per_day": round(len(groups) / days, 1),
            "unclear": result["unclear"],
            "all": summarise_outcomes(outcomes),
            "size": split("size", list(SIZES)),
            "length": split("length_minutes", LENGTHS_MINUTES),
            "shape": split("shape", SHAPES),
            "size_and_length": {
                f"{size} {length}": summarise_outcomes(
                    [
                        o
                        for o in outcomes
                        if (o.event.size, o.event.length_minutes) == (size, length)
                    ]
                )
                for size in SIZES
                for length in LENGTHS_MINUTES
            },
        }

    def find_all_faults(self, missing: np.ndarray, stuck: np.ndarray, period: str) -> list[Event]:
        start, end = self.stream.periods[period]
        examined = self.stream.examined[start:end]
        return find_faults(
            missing[start:end] & examined,
            stuck[start:end] & examined,
            self.settings.missing_readings,
            start,
        )

    def evaluate_faults(self) -> dict[str, Any]:
        """Faults follow fixed rules, so this only checks that they work as intended."""
        known = np.isfinite(self.stream.speed) & self.stream.examined
        faults = draw_faults(
            known, self.stream.periods["test"], TEST_SEED, self.settings.faults_each
        )
        source = add_faults(self.source_mph, faults)
        hours = self.stream.calendar.hour[: len(source)]
        _, missing, stuck = judge_readings(source, hours, Rules())
        found = self.find_all_faults(missing, stuck, "test")
        original = self.find_all_faults(self.stream.missing, self.stream.stuck, "test")
        result: dict[str, Any] = {}
        for kind in dict.fromkeys(fault.kind for fault in faults):
            alerts = [event for event in found if event.kind == kind]
            before = [event for event in original if event.kind == kind]
            result[kind] = {
                str(length): summarise_outcomes(
                    judge_events(
                        [f for f in faults if (f.kind, f.length_minutes) == (kind, length)],
                        alerts,
                        before,
                    )[0]
                )
                for length in FAULT_LENGTHS_MINUTES
            }
        return result

    # Alerts of the replayed period

    def replay(self) -> dict[str, Any]:
        """Describe every alert of the test period, found with the chosen method."""
        choice = self.read_choice()
        limits = read_limits(choice["methods"][choice["selected"]]["limits"])
        start, end = self.stream.periods["test"]
        values = build_indicators(self.stream, self.profile, start, end)
        scores = self.forest.score(values)
        events = detect(values, scores, limits, self.settings, start)
        events += self.find_all_faults(self.stream.missing, self.stream.stuck, "test")
        groups = group_events(events, self.pairs, self.settings.group_minutes)
        content = json.dumps(
            [choice["data_version"], choice["settings"], METHOD_VERSION, describe_limits(limits)]
        )
        result = {
            "version": hashlib.sha256(content.encode()).hexdigest()[:12],
            "data_version": self.stream.version,
            "method": choice["selected"],
            "limits": describe_limits(limits),
            "day_types": list(DAY_TYPE_LABELS[self.profile.scheme]),
            "period": [self.stream.index[row].isoformat() for row in (start, end - 1)],
            "alerts": [self.describe(group, values, start) for group in groups],
        }
        write_json(self.paths.historical, result)
        return result

    def tell_time(self, row: int) -> str:
        types = get_day_types(self.stream.calendar, self.profile.scheme)
        return DAY_TYPE_LABELS[self.profile.scheme][types[row]]

    def describe(self, group: Group, values: Indicators, offset: int) -> dict[str, Any]:
        """Everything that is stored about one alert."""
        stream, first = self.stream, group.first
        column, detected = first.column, first.detected - offset
        step = pd.Timedelta(minutes=INTERVAL_MINUTES)
        others = len(group.columns) - 1
        rows = slice(first.start - offset, first.end - offset)
        figures: dict[str, Any] = {
            "places": len(group.columns),
            "duration_minutes": (group.end - group.start) * INTERVAL_MINUTES,
            "free_flow_kmh": round_or_none(self.profile.free_flow[column]),
        }
        if group.kind in TRAFFIC_KINDS:
            levels = [
                get_levels(stream.speed[e.start : e.end, e.column], self.profile.free_flow[e.column])
                for e in group.events
            ]
            speed = float(values.speed[detected, column])
            normal = float(values.normal[detected, column])
            if group.kind == DROP:
                # The strongest drop among the readings that raised the alert
                raising = np.arange(first.start - offset, detected + 1)
                row = int(raising[np.nanargmax(values.fall[raising, column])])
                earlier = stream.speed[row + offset - BEFORE_READINGS : row + offset, column]
                speed, normal = float(values.speed[row, column]), float(values.normal[row, column])
                reason = describe.explain_drop(
                    float(np.nanmedian(earlier)), speed, normal, self.tell_time(row + offset)
                )
            else:
                share = float(values.usual_congestion[detected, column])
                reason = describe.explain_congestion(
                    speed, normal, share, self.tell_time(first.detected)
                )
            reason = describe.add_places(
                reason,
                others,
                "neighbouring sensor was unusually slow",
                "neighbouring sensors were unusually slow",
            )
            lowest = int(np.nanargmin(values.speed[rows, column])) + rows.start
            severity = describe.rate_traffic(levels, INTERVAL_MINUTES)
            level = describe.get_worst_level(levels)
            figures |= {
                "lowest_speed_kmh": round_or_none(values.speed[lowest, column]),
                "normal_speed_kmh": round_or_none(values.normal[lowest, column]),
            }
        else:
            minutes = (first.end - first.start) * INTERVAL_MINUTES
            level = None
            severity = describe.rate_fault(
                max(e.end - e.start for e in group.events) * INTERVAL_MINUTES, others + 1
            )
            if group.kind == MISSING:
                reason = describe.explain_missing(minutes)
                more = "sensor lost its data", "sensors lost their data"
            else:
                reason = describe.explain_stuck(
                    float(stream.received[first.detected, column]), minutes
                )
                more = "sensor stopped changing", "sensors stopped changing"
            reason = describe.add_places(reason, others, *more)
        times = stream.index
        return {
            "key": f"{group.kind}:{stream.network.sensor_ids[column]}:"
            f"{times[first.start].strftime('%Y-%m-%dT%H:%MZ')}",
            "kind": group.kind,
            "severity": severity,
            "level": level,
            "started_at": times[group.start].isoformat(),
            "detected_at": (times[first.detected] + step).isoformat(),
            "ended_at": (times[group.end - 1] + step).isoformat(),
            "sensors": [
                {
                    "id": stream.network.sensor_ids[event.column],
                    "started_at": times[event.start].isoformat(),
                    "ended_at": (times[event.end - 1] + step).isoformat(),
                }
                for event in group.events
            ],
            "reason": reason,
            "figures": figures,
            "series": self.build_chart(group),
        }

    def build_chart(self, group: Group) -> dict[str, Any]:
        """Actual and normal speed at the first sensor, with an hour before and after."""
        stream, column = self.stream, group.first.column
        rows = slice(
            max(group.start - CHART_READINGS, 0),
            min(group.end + CHART_READINGS, group.start + LONGEST_CHART, len(stream.index)),
        )
        shown = stream.examined[rows, column]
        return describe.build_series(
            times=[time.isoformat() for time in stream.index[rows]],
            actual_kmh=np.where(shown, stream.received[rows, column], np.nan),
            normal_kmh=self.profile.look_up("median", stream.calendar, rows)[:, column],
            normal_low_kmh=self.profile.look_up("low", stream.calendar, rows)[:, column],
        )


def round_or_none(value: float) -> float | None:
    return round(float(value), 1) if np.isfinite(value) else None
