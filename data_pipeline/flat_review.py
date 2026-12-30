"""Compares limits for flat readings, using neighbouring sensors as evidence."""

from dataclasses import replace
from typing import Any

import numpy as np

from data_pipeline import detection
from data_pipeline.config import Rules
from data_pipeline.dataset import READINGS_PER_HOUR

COMPARED_HOURS = (1, 2, 3, 6)


def find_long_runs(positions: np.ndarray, limit: int) -> list[tuple[int, int, int]]:
    """Return the first row, the row after the last one and the column of each run."""
    is_end = np.ones(positions.shape, dtype=bool)
    is_end[:-1] = positions[1:] == 1
    return [
        (int(row - positions[row, column] + 1), int(row + 1), int(column))
        for row, column in np.argwhere(is_end & (positions > limit))
    ]


def describe_limit(
    values: np.ndarray,
    hours: np.ndarray,
    changing_neighbours: np.ndarray,
    positions: np.ndarray,
    rules: Rules,
) -> dict[str, Any]:
    too_long = positions > rules.flat_limit_readings
    removed = detection.find_flat(values, hours, rules)
    result: dict[str, Any] = {
        "limit_hours": rules.flat_limit_hours,
        "readings_over_limit": int(too_long.sum()),
        "steady_night_readings_kept": int((too_long & ~removed).sum()),
        "readings_removed": int(removed.sum()),
        "sensors_affected": int(removed.any(axis=0).sum()),
        "removed_by_local_hour": np.bincount(
            hours[np.nonzero(removed)[0]], minlength=24
        ).tolist(),
    }
    if removed.any():
        low, median, high = np.percentile(values[removed], (5, 50, 95))
        result |= {
            "median_speed_mph": round(float(median), 1),
            "speed_range_mph": [round(float(low), 1), round(float(high), 1)],
            "neighbours_changing_percent": to_percent(changing_neighbours[removed]),
        }
    return result


def to_percent(shares: np.ndarray) -> float | None:
    known = shares[~np.isnan(shares)]
    return round(100 * float(known.mean()), 1) if len(known) else None


def describe_runs(
    runs: list[tuple[int, int, int]],
    values: np.ndarray,
    night: np.ndarray,
    neighbours: np.ndarray,
    all_runs: list[tuple[int, int, int]],
) -> dict[str, Any]:
    """Summarise runs by how the sensor and its neighbours behave."""
    if not runs:
        return {"runs": 0}
    unchanged = np.zeros(values.shape, dtype=bool)
    unchanged[1:] = values[1:] == values[:-1]
    usual_repeats = {
        True: unchanged[night].mean(axis=0),
        False: unchanged[~night].mean(axis=0),
    }
    spans: dict[tuple[int, int], int] = {}
    for start, end, _ in all_runs:
        spans[start, end] = spans.get((start, end), 0) + 1

    movement, difference, repeats = [], [], []
    for start, end, column in runs:
        nearby = values[start:end, neighbours[column]]
        if nearby.size:
            movement.append(np.median(np.ptp(nearby, axis=0)))
        at_night = night[start:end].mean() > 0.5
        usual = np.median(values[night if at_night else ~night, column])
        difference.append(abs(values[start, column] - usual))
        repeats.append(usual_repeats[bool(at_night)][column])
    lengths = [end - start for start, end, _ in runs]
    return {
        "runs": len(runs),
        "sensors": len({column for _, _, column in runs}),
        "median_hours": round(float(np.median(lengths)) / READINGS_PER_HOUR, 1),
        "neighbour_movement_mph": (
            round(float(np.median(movement)), 1) if movement else None
        ),
        "difference_from_usual_mph": round(float(np.median(difference)), 1),
        "usual_repeat_percent": round(100 * float(np.median(repeats)), 1),
        "same_span_as_other_sensor_percent": round(
            100 * float(np.mean([spans[start, end] > 1 for start, end, _ in runs])), 1
        ),
    }


def review_flat_readings(
    values: np.ndarray, hours: np.ndarray, weights: np.ndarray, rules: Rules
) -> dict[str, Any]:
    neighbours = np.maximum(weights, weights.T) > 0
    np.fill_diagonal(neighbours, False)
    changed = np.zeros(values.shape)
    changed[1:] = values[1:] != values[:-1]
    counts = neighbours.sum(axis=0)
    # Sensors without neighbours give no evidence and become NaN.
    changing = np.full(values.shape, np.nan)
    np.divide(changed @ neighbours, counts, out=changing, where=counts > 0)

    positions = detection.get_run_positions(values)
    night = detection.is_night(hours, rules)
    runs = [
        run
        for run in find_long_runs(positions, rules.flat_limit_readings)
        if not np.isnan(values[run[0], run[2]]) and values[run[0], run[2]] > 0
    ]
    steady = detection.find_steady_night(values, positions, hours, rules)
    # A run whose last reading is still steady night traffic lies within one night.
    overnight = [run for run in runs if steady[run[1] - 1, run[2]]]
    daytime = [run for run in runs if not night[run[0] : run[1]].any()]
    classified = {*overnight, *daytime}
    mixed = [run for run in runs if run not in classified]
    kept_overnight = sum(
        end - start - rules.flat_limit_readings for start, end, _ in overnight
    )
    kept = int((steady & (positions > rules.flat_limit_readings)).sum())
    return {
        "usual_neighbours_changing_percent": to_percent(changing[1:]),
        "limits": [
            describe_limit(
                values,
                hours,
                changing,
                positions,
                replace(rules, flat_limit_hours=limit),
            )
            for limit in sorted({*COMPARED_HOURS, rules.flat_limit_hours})
        ],
        # Such a run may already have been a fault during the night.
        "kept_before_a_flat_day": kept - kept_overnight,
        "runs_over_limit": {
            "within one night": describe_runs(overnight, values, night, neighbours, runs),
            "within one day": describe_runs(daytime, values, night, neighbours, runs),
            "day and night": describe_runs(mixed, values, night, neighbours, runs),
        },
    }
