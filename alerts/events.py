"""Turns unusual readings of one sensor into alerts with a start, a detection and an end."""

from dataclasses import dataclass

import numpy as np

from alerts.methods import Flags

DROP, CONGESTION, MISSING, STUCK = (
    "sudden_drop",
    "unusual_congestion",
    "missing_data",
    "stuck_sensor",
)
TRAFFIC_KINDS = (DROP, CONGESTION)


@dataclass(frozen=True)
class Event:
    """Rows of the readings. The end is the row after the last unusual reading."""

    column: int
    kind: str
    start: int
    detected: int
    end: int


def follow(
    opening: np.ndarray, lasting: np.ndarray, readings: int, quiet: int, offset: int = 0
) -> list[tuple[int, int, int, int]]:
    """Open an alert after some readings in a row and close it after some quiet ones.

    It moves from one reading to the next, so no decision uses a later reading. Returns the
    column, start, detection and end of each alert.
    """
    rows, sensors = opening.shape
    streak = np.zeros(sensors, dtype=np.int32)
    silent = np.zeros(sensors, dtype=np.int32)
    is_open = np.zeros(sensors, dtype=bool)
    started, detected, last = (np.zeros(sensors, dtype=np.int32) for _ in range(3))
    found = []
    # Nothing can happen at times without any unusual reading and without an open alert.
    active = opening.any(axis=1)

    def close(columns: np.ndarray) -> None:
        for column in columns:
            found.append(
                (
                    int(column),
                    int(started[column]) + offset,
                    int(detected[column]) + offset,
                    int(last[column]) + 1 + offset,
                )
            )

    any_open = False
    for row in range(rows):
        if not active[row] and not any_open:
            streak[:] = 0
            continue
        streak = np.where(opening[row], streak + 1, 0)
        if any_open:
            stays = lasting[row] | opening[row]
            last[is_open & stays] = row
            silent = np.where(stays, 0, silent + 1)
            ending = is_open & (silent >= quiet)
            if ending.any():
                close(np.flatnonzero(ending))
                is_open &= ~ending
        new = ~is_open & (streak >= readings)
        if new.any():
            is_open |= new
            started[new], detected[new], last[new] = row - readings + 1, row, row
            silent[new] = 0
        any_open = bool(is_open.any())
    close(np.flatnonzero(is_open))
    return found


def find_traffic_events(
    flags: Flags, readings: int, quiet: int, offset: int = 0
) -> list[Event]:
    """Alerts of slow traffic. A drop within the readings that raise it decides the kind."""
    opening = flags.drop | flags.congestion
    events = []
    for column, start, detected, end in follow(opening, flags.lasting, readings, quiet, offset):
        dropped = flags.drop[start - offset : detected - offset + 1, column].any()
        events.append(Event(column, DROP if dropped else CONGESTION, start, detected, end))
    return events


def find_faults(
    missing: np.ndarray, stuck: np.ndarray, missing_readings: int, offset: int = 0
) -> list[Event]:
    """Alerts of sensors without readings or with a value that no longer changes."""
    events = [
        Event(column, MISSING, start, detected, end)
        for column, start, detected, end in follow(missing, missing, missing_readings, 1, offset)
    ]
    # A reading only counts as stuck after an hour without change, so one is enough.
    events += [
        Event(column, STUCK, start, detected, end)
        for column, start, detected, end in follow(stuck, stuck, 1, 1, offset)
    ]
    return events
