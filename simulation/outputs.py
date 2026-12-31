"""Reads the files that SUMO writes."""

import xml.etree.ElementTree as ET
from collections.abc import Iterator
from pathlib import Path

import pandas as pd

# A network is gridlocked if at least this share of the vehicles stands for this long.
STANDING_SHARE = 0.5
FEWEST_RUNNING = 100
GRIDLOCK_MINUTES = 15


def read_intervals(path: Path) -> Iterator[tuple[int, ET.Element]]:
    """Yield every edge with the start of its interval, without keeping the whole file."""
    begin = 0
    for event, item in ET.iterparse(path, events=("start", "end")):
        if event == "start" and item.tag == "interval":
            begin = round(float(item.attrib["begin"]))
        elif event == "end" and item.tag == "edge":
            yield begin, item
            item.clear()


def read_edges(path: Path) -> pd.DataFrame:
    """One row per edge and interval with traffic."""
    rows = []
    for begin, item in read_intervals(path):
        get = item.attrib.get
        time = float(get("sampledSeconds", 0))
        rows.append(
            (
                item.attrib["id"],
                begin // 60,
                time,
                time * float(get("speed", 0)),
                float(get("waitingTime", 0)),
                int(get("entered", 0)) + int(get("departed", 0)),
                int(get("teleported", 0)),
            )
        )
    columns = ["edge", "minute", "seconds", "metres", "waiting_s", "vehicles", "teleported"]
    return pd.DataFrame(rows, columns=columns)


def read_statistics(path: Path) -> dict:
    root = ET.parse(path).getroot()

    def get(tag: str, name: str, default: float = 0) -> float:
        item = root.find(tag)
        return default if item is None else float(item.attrib.get(name, default))

    inserted = int(get("vehicles", "inserted"))
    finished = int(get("vehicleTripStatistics", "count"))
    return {
        "loaded": int(get("vehicles", "loaded")),
        "inserted": inserted,
        "running": int(get("vehicles", "running")),
        "waiting": int(get("vehicles", "waiting")),
        "teleports": {
            name: int(get("teleports", name)) for name in ("total", "jam", "yield", "wrongLane")
        },
        "collisions": int(get("safety", "collisions")),
        "emergency_stops": int(get("safety", "emergencyStops")),
        "emergency_braking": int(get("safety", "emergencyBraking")),
        "finished": finished,
        "average_trip_m": get("vehicleTripStatistics", "routeLength"),
        "average_trip_s": get("vehicleTripStatistics", "duration"),
        "average_loss_s": get("vehicleTripStatistics", "timeLoss"),
        "average_depart_delay_s": get("vehicleTripStatistics", "departDelay"),
        "vehicle_seconds": round(
            get("performance", "vehicleUpdatesPerSecond") * get("performance", "clockDuration")
        ),
    }


def read_steps(path: Path) -> pd.DataFrame:
    rows = [
        {
            "minute": float(item.attrib["time"]) / 60,
            "running": int(item.attrib["running"]),
            "standing": int(item.attrib["halting"]),
        }
        for _, item in ET.iterparse(path)
        if item.tag == "step"
    ]
    return pd.DataFrame(rows, columns=["minute", "running", "standing"])


def find_longest_gridlock(steps: pd.DataFrame) -> int:
    """Longest time in minutes during which most vehicles stood still."""
    blocked = (steps["running"] >= FEWEST_RUNNING) & (
        steps["standing"] >= STANDING_SHARE * steps["running"]
    )
    groups = (blocked != blocked.shift()).cumsum()[blocked]
    if groups.empty:
        return 0
    minutes = steps["minute"][blocked].groupby(groups)
    step = steps["minute"].diff().median()
    return round(float((minutes.max() - minutes.min()).max() + step))
