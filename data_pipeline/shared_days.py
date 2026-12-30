"""Checks whether sensors that report the same day could have seen the same traffic."""

from typing import Any

import numpy as np
import pandas as pd

from data_pipeline import detection
from data_pipeline.sources import RawData

EARTH_RADIUS_KM = 6371.0
# Fewer days say little about how often two sensors normally agree.
MIN_OTHER_DAYS = 30
PAIR_COLUMNS = [
    "sensor_id",
    "other_sensor_id",
    "distance_km",
    "relation",
    "days",
    "other_days",
    "usual_match_percent",
]


def get_distance_km(
    latitude: np.ndarray, longitude: np.ndarray, first: int, second: int
) -> float:
    """Great-circle distance by the haversine formula."""
    lat, lon = np.radians(latitude), np.radians(longitude)
    half = (
        np.sin((lat[first] - lat[second]) / 2) ** 2
        + np.cos(lat[first])
        * np.cos(lat[second])
        * np.sin((lon[first] - lon[second]) / 2) ** 2
    )
    return float(2 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(half)))


def get_relation(connected: bool, same_road: bool) -> str:
    if connected:
        return "connected, same road" if same_road else "connected, other road"
    return "not connected, same road" if same_road else "not connected, other road"


def compare_shared_days(raw: RawData, copies: pd.DataFrame) -> pd.DataFrame:
    """List each pair of sensors that report the same day, with its usual agreement.

    `days` counts shared days. The usual agreement is the share of equal readings on
    all days on which neither sensor is flagged.
    """
    speeds = raw.speeds.sort_index()
    ids = list(speeds.columns)
    days, arranged = detection.arrange_by_day(
        speeds.to_numpy(), pd.DatetimeIndex(speeds.index)
    )
    columns = {sensor: column for column, sensor in enumerate(ids)}
    flagged = np.zeros((len(days), len(ids)), dtype=bool)
    flagged[
        days.get_indexer(copies["copied_day"]), copies["sensor_id"].map(columns).to_numpy(int)
    ] = True
    same_day = copies[copies["copied_day"] == copies["source_day"]]
    targets = set(
        zip(days.get_indexer(same_day["copied_day"]), same_day["sensor_id"].map(columns))
    )

    pairs: dict[tuple[int, int], int] = {}
    for members in detection.group_varying_days(arranged).values():
        for day in {day for day, _ in members}:
            sensors = [sensor for other, sensor in members if other == day]
            for position, first in enumerate(sensors):
                for second in sensors[position + 1 :]:
                    if (day, first) in targets or (day, second) in targets:
                        pairs[first, second] = pairs.get((first, second), 0) + 1

    sensors = raw.sensors.set_index("sensor_id").loc[ids]
    weights = pd.DataFrame(
        raw.connection_weights, index=raw.connection_ids, columns=raw.connection_ids
    ).loc[ids, ids].to_numpy()
    latitude, longitude = sensors["Latitude"].to_numpy(), sensors["Longitude"].to_numpy()
    roads = list(zip(sensors["Fwy"], sensors["Dir"], strict=True))
    rows = []
    for (first, second), count in sorted(pairs.items()):
        others = ~flagged[:, first] & ~flagged[:, second]
        equal = arranged[others][:, :, first] == arranged[others][:, :, second]
        enough = others.sum() >= MIN_OTHER_DAYS
        rows.append(
            (
                ids[first],
                ids[second],
                round(get_distance_km(latitude, longitude, first, second), 3),
                get_relation(
                    weights[first, second] > 0 or weights[second, first] > 0,
                    roads[first] == roads[second],
                ),
                count,
                int(others.sum()),
                round(100 * float(equal.mean()), 2) if enough else np.nan,
            )
        )
    return pd.DataFrame(rows, columns=PAIR_COLUMNS)


def summarise_shared_days(pairs: pd.DataFrame, copies: pd.DataFrame) -> dict[str, Any]:
    same_day = copies[copies["copied_day"] == copies["source_day"]]

    def get_number(value: float) -> float | None:
        return None if np.isnan(value) else round(float(value), 2)

    return {
        "sensor_days": len(same_day),
        "sensors": int(same_day["sensor_id"].nunique()),
        "days": sorted({str(day.date()) for day in same_day["copied_day"]}),
        "pairs": len(pairs),
        "pairs_without_comparison": int(pairs["usual_match_percent"].isna().sum()),
        "relations": [
            {
                "relation": relation,
                "pairs": len(rows),
                "nearest_km": get_number(rows["distance_km"].min()),
                "median_km": get_number(rows["distance_km"].median()),
                "farthest_km": get_number(rows["distance_km"].max()),
                "usual_match_percent": get_number(rows["usual_match_percent"].median()),
                "highest_usual_match_percent": get_number(
                    rows["usual_match_percent"].max()
                ),
            }
            for relation, rows in pairs.groupby("relation")
        ],
    }
