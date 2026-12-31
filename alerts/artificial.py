"""Adds slowdowns and faults of known place, time and size to copies of the readings.

There is no list of real incidents for these sensors. The copies exist in memory only and are
never stored, so an artificial event cannot be mistaken for a real one.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from alerts.events import Event
from alerts.readings import Stream
from data_pipeline.dataset import INTERVAL_MINUTES, READINGS_PER_DAY, READINGS_PER_HOUR

# Share of the speed that is lost
SIZES = {"small": 0.25, "medium": 0.45, "large": 0.7}
LENGTHS_MINUTES = (15, 30, 60, 120)
SHAPES = ("sudden", "gradual")
# A gradual event reaches its full size after this many readings.
RISE_READINGS = 6
# An alert shortly after the end still belongs to the event.
GRACE_READINGS = 2
# No other event at the same sensor lies this close.
CLEAR_READINGS = READINGS_PER_HOUR


@dataclass(frozen=True)
class ArtificialEvent:
    column: int
    start: int
    end: int
    size: str
    length_minutes: int
    shape: str


def draw_events(
    stream: Stream,
    known: np.ndarray,
    period: tuple[int, int],
    seed: int,
    hours: tuple[int, int],
) -> list[ArtificialEvent]:
    """Draw at most one event for each sensor and day, with every combination equally often.

    `known` marks the readings that can be judged. All readings of an event must be known.
    """
    rng = np.random.default_rng(seed)
    start, end = period
    combinations = [
        (size, length, shape) for size in SIZES for length in LENGTHS_MINUTES for shape in SHAPES
    ]
    _, days = np.unique(stream.calendar.date[start:end], return_inverse=True)
    in_hours = (stream.calendar.hour[start:end] >= hours[0]) & (
        stream.calendar.hour[start:end] < hours[1]
    )
    places = [
        (column, day) for day in range(days.max() + 1) for column in range(known.shape[1])
    ]
    order = rng.permutation(len(places))
    events = []
    for number, place in enumerate(order):
        column, day = places[place]
        size, length, shape = combinations[number % len(combinations)]
        count = length // INTERVAL_MINUTES
        rows = np.flatnonzero((days == day) & in_hours)
        if len(rows) <= count:
            continue
        first = start + int(rng.choice(rows))
        last = first + count
        around = slice(max(first - CLEAR_READINGS, start), last + CLEAR_READINGS)
        if last + CLEAR_READINGS > end or not known[around, column].all():
            continue
        events.append(ArtificialEvent(column, first, last, size, length, shape))
    return sorted(events, key=lambda event: (event.start, event.column))


def add_events(speed: np.ndarray, events: Sequence[ArtificialEvent]) -> np.ndarray:
    """Return a copy with the events. The given readings do not change."""
    changed = speed.copy()
    for event in events:
        count = event.end - event.start
        strength = np.full(count, SIZES[event.size], dtype=np.float32)
        if event.shape == "gradual":
            rise = min(RISE_READINGS, count)
            strength[:rise] *= np.arange(1, rise + 1) / rise
        changed[event.start : event.end, event.column] *= 1 - strength
    return changed


@dataclass(frozen=True)
class Outcome:
    event: ArtificialEvent
    found: bool
    delay_minutes: float | None


def judge_events(
    events: Sequence[ArtificialEvent], alerts: Sequence[Event], original: Sequence[Event]
) -> tuple[list[Outcome], int]:
    """Decide which artificial events were found, and count those that cannot be judged.

    An event is found if an alert is raised at its sensor while it lasts or up to ten minutes
    later. Events during an alert that exists without them prove nothing and are left out.
    """
    by_column: dict[int, list[Event]] = {}
    for alert in alerts:
        by_column.setdefault(alert.column, []).append(alert)
    before: dict[int, list[Event]] = {}
    for alert in original:
        before.setdefault(alert.column, []).append(alert)
    outcomes, unclear = [], 0
    for event in events:
        until = event.end + GRACE_READINGS
        if any(a.start < until and a.end > event.start for a in before.get(event.column, ())):
            unclear += 1
            continue
        raised = [
            alert.detected
            for alert in by_column.get(event.column, ())
            if event.start <= alert.detected < until
        ]
        delay = (min(raised) - event.start + 1) * INTERVAL_MINUTES if raised else None
        outcomes.append(Outcome(event, bool(raised), delay))
    return outcomes, unclear


def summarise_outcomes(outcomes: Sequence[Outcome]) -> dict[str, float | int | None]:
    delays = [outcome.delay_minutes for outcome in outcomes if outcome.found]
    return {
        "events": len(outcomes),
        "found": len(delays),
        "share_found": round(len(delays) / len(outcomes), 4) if outcomes else None,
        "median_delay_minutes": float(np.median(delays)) if delays else None,
        "mean_delay_minutes": round(float(np.mean(delays)), 1) if delays else None,
    }


# Faults of sensors


@dataclass(frozen=True)
class ArtificialFault:
    column: int
    start: int
    end: int
    kind: str
    length_minutes: int


FAULT_LENGTHS_MINUTES = (15, 30, 60, 120, 360)


def draw_faults(
    known: np.ndarray, period: tuple[int, int], seed: int, each: int
) -> list[ArtificialFault]:
    """Draw the same number of faults of each kind and length, at different sensors or days."""
    rng = np.random.default_rng(seed)
    start, end = period
    faults: list[ArtificialFault] = []
    used: set[tuple[int, int]] = set()
    for kind in ("missing_data", "stuck_sensor"):
        for length in FAULT_LENGTHS_MINUTES:
            count, drawn = length // INTERVAL_MINUTES, 0
            for _ in range(each * 50):
                if drawn == each:
                    break
                column = int(rng.integers(known.shape[1]))
                first = int(rng.integers(start + CLEAR_READINGS, end - count - CLEAR_READINGS))
                place = column, first // READINGS_PER_DAY
                around = slice(first - CLEAR_READINGS, first + count + CLEAR_READINGS)
                if place in used or not known[around, column].all():
                    continue
                used.add(place)
                faults.append(ArtificialFault(column, first, first + count, kind, length))
                drawn += 1
    return faults


def add_faults(source_mph: np.ndarray, faults: Sequence[ArtificialFault]) -> np.ndarray:
    """Return a copy in which readings are missing or repeat the last value."""
    changed = source_mph.copy()
    for fault in faults:
        rows = slice(fault.start, fault.end)
        missing = fault.kind == "missing_data"
        changed[rows, fault.column] = (
            np.nan if missing else source_mph[fault.start - 1, fault.column]
        )
    return changed
