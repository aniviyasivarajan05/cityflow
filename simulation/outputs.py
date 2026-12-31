"""Reads the files that SUMO writes."""

import re
import xml.etree.ElementTree as ET
from collections import Counter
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


def read_last_step(path: Path) -> float | None:
    """The last second that a program still running has written, or None."""
    try:
        with path.open("rb") as file:
            file.seek(max(path.stat().st_size - 4096, 0))
            found = re.findall(rb'<step time="([\d.]+)"', file.read())
    except FileNotFoundError:
        return None
    return float(found[-1]) if found else None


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


def read_stops(path: Path, interval_minutes: int) -> pd.DataFrame:
    """Seconds for which vehicles stood on purpose, by edge and interval."""
    seconds: Counter[tuple[str, int]] = Counter()
    step = interval_minutes * 60
    for _, item in ET.iterparse(path):
        if item.tag != "stopinfo":
            continue
        start, end = float(item.attrib["started"]), float(item.attrib["ended"])
        edge = item.attrib["lane"].rsplit("_", 1)[0]
        while start < end:
            following = min(end, (start // step + 1) * step)
            seconds[edge, round(start // step * interval_minutes)] += following - start
            start = following
        item.clear()
    rows = [(edge, minute, value) for (edge, minute), value in seconds.items()]
    return pd.DataFrame(rows, columns=["edge", "minute", "stopped_s"])


def subtract_stops(edges: pd.DataFrame, stops: pd.DataFrame) -> pd.DataFrame:
    """Leave out the time at bus stops and at the kerb, which is not part of driving.

    Those who wait behind such a vehicle keep their time.
    """
    rows = edges.merge(stops, on=["edge", "minute"], how="left")
    stopped = rows.pop("stopped_s").fillna(0)
    return rows.assign(seconds=(rows["seconds"] - stopped).clip(lower=0.0))


def read_test_cars(path: Path) -> pd.DataFrame:
    """Journey speed of each finished lap: the length divided by the time with all stops."""
    rows = []
    for _, item in ET.iterparse(path):
        if item.tag == "vehicle" and "arrival" in item.attrib:
            depart, arrival = float(item.attrib["depart"]), float(item.attrib["arrival"])
            length = float(item.attrib["routeLength"])
            rows.append((depart / 60, length, 3.6 * length / (arrival - depart)))
    return pd.DataFrame(rows, columns=["minute", "length_m", "journey_kmh"])


WARNINGS = (
    (
        "overlap",
        re.compile(
            r"Vehicle '([^']+)'; (?:\w+ )?collision with vehicle '([^']+)', "
            r"lane='([^']+)'"
        ),
    ),
    (
        "teleport",
        re.compile(r"Teleporting vehicle '([^']+)'; waited too long \(([^)]+)\), lane='([^']+)'"),
    ),
    (
        "emergency stop",
        re.compile(r"Vehicle '([^']+)' performs emergency stop at the end of lane '([^']+)'"),
    ),
)


def read_warnings(log: Path, vehicles: pd.Series) -> pd.DataFrame:
    """Every warning about traffic with its lane, its reason and the types of vehicles."""

    def get_type(name: str) -> str:
        return vehicles.iloc[int(name)] if name.isdigit() else "car"

    rows = []
    for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
        for kind, pattern in WARNINGS:
            found = pattern.search(line)
            if not found:
                continue
            parts = found.groups()
            reason, types = "", get_type(parts[0])
            if kind == "overlap":
                reason = "in a junction" if parts[2].startswith(":") else "on a road"
                types = " and ".join(sorted((get_type(parts[0]), get_type(parts[1]))))
            elif kind == "teleport":
                reason = parts[1]
            else:
                reason = "lane without the next turn"
                if "because there is no connection" not in line:
                    reason = "other"
            rows.append((kind, reason, types, parts[-1]))
            break
    return pd.DataFrame(rows, columns=["kind", "reason", "vehicles", "lane"])
