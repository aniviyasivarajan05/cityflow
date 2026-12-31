"""Joins alerts of the same disturbance, so that one jam is not reported many times."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np

from alerts.events import TRAFFIC_KINDS, Event
from data_pipeline.dataset import INTERVAL_MINUTES


@dataclass(frozen=True)
class Group:
    """Alerts of one disturbance, in order of their detection."""

    events: tuple[Event, ...]

    @property
    def first(self) -> Event:
        return self.events[0]

    @property
    def kind(self) -> str:
        return self.first.kind

    @property
    def start(self) -> int:
        return min(event.start for event in self.events)

    @property
    def end(self) -> int:
        return max(event.end for event in self.events)

    @property
    def columns(self) -> list[int]:
        """Each place once, the first one in front."""
        return list(dict.fromkeys(event.column for event in self.events))


def join(
    events: Sequence[Event], belongs: Callable[[Event, Event], bool]
) -> list[Group]:
    """Add each alert, in order of detection, to the groups that it belongs to.

    `belongs` compares a new alert with an earlier one. Several groups become one if the new
    alert connects them.
    """
    groups: list[list[Event]] = []
    for event in sorted(events, key=lambda e: (e.detected, e.start, e.column)):
        matching = [g for g in groups if any(belongs(event, known) for known in g)]
        groups = [g for g in groups if not any(g is m for m in matching)]
        groups.append([*(known for g in matching for known in g), event])
    result = [
        Group(tuple(sorted(g, key=lambda e: (e.detected, e.start, e.column)))) for g in groups
    ]
    return sorted(result, key=lambda g: (g.start, g.first.column))


def list_pairs(*neighbours: np.ndarray) -> set[tuple[int, int]]:
    """Every pair of connected columns in both orders, and each column with itself."""
    pairs = {(column, column) for column in range(len(neighbours[0]))}
    for table in neighbours:
        for column, others in enumerate(table):
            for other in others[others >= 0]:
                pairs |= {(column, int(other)), (int(other), column)}
    return pairs


def group_events(
    events: Sequence[Event],
    pairs: set[tuple[int, int]],
    minutes: int,
    interval_minutes: int = INTERVAL_MINUTES,
) -> list[Group]:
    """Join slow traffic at the same or a neighbouring place that is close in time.

    A new alert belongs to one that is still open or ended at most `minutes` earlier. Faults of
    sensors are not caused by traffic: they belong together if they start at the same moment,
    wherever they are, because the data was then lost for all of them at once.
    """
    gap = minutes // interval_minutes

    def is_near(new: Event, known: Event) -> bool:
        return new.detected <= known.end + gap and (new.column, known.column) in pairs

    def is_same_loss(new: Event, known: Event) -> bool:
        return new.kind == known.kind and new.start == known.start

    traffic = [event for event in events if event.kind in TRAFFIC_KINDS]
    faults = [event for event in events if event.kind not in TRAFFIC_KINDS]
    groups = join(traffic, is_near) + join(faults, is_same_loss)
    return sorted(groups, key=lambda g: (g.start, g.first.column))


def measure_neighbours(
    events: Sequence[Event], pairs: set[tuple[int, int]], columns: int, minutes: int, seed: int
) -> dict[str, float]:
    """Compare how often a neighbour and a random sensor have an alert at about the same time.

    Grouping neighbours is only justified if theirs coincide far more often.
    """
    gap = minutes // INTERVAL_MINUTES
    by_column: dict[int, list[Event]] = {}
    for event in events:
        by_column.setdefault(event.column, []).append(event)
    neighbours: dict[int, list[int]] = {}
    for first, second in sorted(pairs):
        if first != second:
            neighbours.setdefault(first, []).append(second)
    rng = np.random.default_rng(seed)

    def coincides(event: Event, column: int) -> bool:
        return any(
            abs(other.detected - event.detected) <= gap for other in by_column.get(column, ())
        )

    near, far = [], []
    for event in events:
        for column in neighbours.get(event.column, ()):
            near.append(coincides(event, column))
            other = int(rng.integers(columns))
            if (event.column, other) not in pairs:
                far.append(coincides(event, other))
    return {
        "neighbour_share": round(float(np.mean(near)), 4) if near else 0.0,
        "random_share": round(float(np.mean(far)), 4) if far else 0.0,
    }
