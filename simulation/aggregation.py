"""Combines the edges of all seeds into one value per road segment and interval."""

from collections.abc import Iterable

import numpy as np
import pandas as pd

from simulation.assumptions import END_HOUR, INTERVAL_MINUTES, START_HOUR

MINUTES = range(START_HOUR * 60, END_HOUR * 60, INTERVAL_MINUTES)
KEYS = ["segment_id", "minute"]


def combine_edges(edges: pd.DataFrame, matches: pd.DataFrame) -> pd.DataFrame:
    """Add up both directions of a segment.

    Time and distance add up. A vehicle passes all parts of a divided edge, so the busiest
    part counts for each direction.
    """
    rows = edges.merge(matches, on="edge", how="inner")
    keys = ["segment_id", "minute"]
    totals = rows.groupby(keys)[["seconds", "metres", "waiting_s", "teleported"]].sum()
    vehicles = rows.groupby([*keys, "backward"])["vehicles"].max().groupby(keys).sum()
    return totals.join(vehicles).reset_index()


def calculate_free_flow(reference: pd.DataFrame, matches: pd.DataFrame) -> pd.Series:
    """Average speed in km/h by segment at times of almost no traffic."""
    totals = combine_edges(reference.assign(minute=0), matches).set_index("segment_id")
    totals = totals[(totals["vehicles"] > 0) & (totals["metres"] > 0)]
    return (3.6 * totals["metres"] / totals["seconds"]).rename("free_flow_kmh")


def calculate_seed(rows: pd.DataFrame, free_flow: pd.Series) -> pd.DataFrame:
    """Speeds, counts and queues of one seed. Intervals without traffic are filled in."""
    index = pd.MultiIndex.from_product([free_flow.index, MINUTES], names=KEYS)
    full = rows.set_index(KEYS).reindex(index)
    counted = full[["seconds", "metres", "waiting_s", "vehicles", "teleported"]].fillna(0)
    # A moment on the road without a distance says nothing about the speed.
    moving = (counted["seconds"] > 0) & (counted["vehicles"] > 0)
    speed = (3.6 * counted["metres"] / counted["seconds"]).where(moving)
    flow = free_flow.reindex(index.get_level_values("segment_id")).to_numpy()
    waiting = (counted["waiting_s"] / counted["vehicles"]).where(moving)
    return pd.DataFrame(
        {
            "vehicles": counted["vehicles"],
            "speed_kmh": speed,
            "speed_ratio": speed / flow,
            "queue_vehicles": counted["waiting_s"] / (INTERVAL_MINUTES * 60),
            "waiting_seconds": waiting,
            "seconds": counted["seconds"],
            "metres": counted["metres"],
        },
        index=index,
    )


def summarise_segments(seeds: Iterable[pd.DataFrame]) -> pd.DataFrame:
    """Average and standard deviation between the seeds."""
    frames = list(seeds)
    combined = pd.concat(frames, keys=range(len(frames)), names=["run"])
    groups = combined.groupby(level=KEYS)
    result = pd.DataFrame(
        {
            "vehicles": groups["vehicles"].mean(),
            "vehicles_sd": groups["vehicles"].std(),
            "speed_kmh": groups["speed_kmh"].mean(),
            "speed_sd": groups["speed_kmh"].std(),
            "speed_ratio": groups["speed_ratio"].mean(),
            "queue_vehicles": groups["queue_vehicles"].mean(),
            "queue_sd": groups["queue_vehicles"].std(),
            "waiting_seconds": groups["waiting_seconds"].mean(),
            "seeds": groups["speed_kmh"].count(),
        }
    )
    return result.reset_index()


def summarise_network(
    seeds: Iterable[pd.DataFrame], lengths: pd.Series, few_vehicles: float, ratio: float
) -> pd.DataFrame:
    """Values of the whole area by interval, with the spread between seeds."""
    rows = []
    for number, seed in enumerate(seeds):
        length = lengths.reindex(seed.index.get_level_values("segment_id")).to_numpy()
        judged = (seed["vehicles"] >= few_vehicles).to_numpy()
        slow = judged & (seed["speed_ratio"] < ratio).to_numpy()
        frame = seed.assign(judged_m=length * judged, congested_m=length * slow)
        totals = frame.groupby(level="minute")[
            ["seconds", "metres", "queue_vehicles", "judged_m", "congested_m"]
        ].sum()
        rows.append(
            pd.DataFrame(
                {
                    "run": number,
                    "speed_kmh": 3.6 * totals["metres"] / totals["seconds"].replace(0, np.nan),
                    "vehicles": totals["seconds"] / (INTERVAL_MINUTES * 60),
                    "queue_vehicles": totals["queue_vehicles"],
                    "congested_share": totals["congested_m"]
                    / totals["judged_m"].replace(0, np.nan),
                }
            )
        )
    combined = pd.concat(rows).reset_index()
    groups = combined.groupby("minute")
    names = ("speed_kmh", "vehicles", "queue_vehicles", "congested_share")
    result = pd.DataFrame({name: groups[name].mean() for name in names})
    for name in names:
        result[f"{name}_sd"] = groups[name].std()
    return result.reset_index()
