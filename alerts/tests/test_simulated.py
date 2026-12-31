import struct

import numpy as np
import pandas as pd
import pytest

from alerts.errors import AlertsError
from alerts.simulated import (
    Limits,
    Roads,
    SimulatedSettings,
    arrange,
    evaluate,
    find_events,
    learn_normal,
    read_middle,
)

ROADS = 8
LIMITS = Limits(6, 0.3, 0.002, 2)
MINUTES = np.arange(360, 1320, 15)


def make_day(seed: int) -> pd.DataFrame:
    """A chain of roads. The second one is always congested in the evening."""
    rng = np.random.default_rng(seed)
    ratio = 0.97 + rng.normal(0, 0.03, (len(MINUTES), ROADS))
    evening = (MINUTES >= 1020) & (MINUTES < 1080)
    ratio[evening, 1] = 0.5 + rng.normal(0, 0.03, evening.sum())
    minute, road = np.meshgrid(MINUTES, np.arange(ROADS) + 100, indexing="ij")
    return pd.DataFrame(
        {
            "seed": seed,
            "segment_id": road.ravel(),
            "minute": minute.ravel(),
            "vehicles": 20.0,
            "speed_ratio": ratio.ravel(),
            "speed_kmh": 40 * ratio.ravel(),
        }
    )


@pytest.fixture
def normal() -> pd.DataFrame:
    return pd.concat([make_day(seed) for seed in range(1, 7)], ignore_index=True)


@pytest.fixture
def roads() -> Roads:
    numbers = range(100, 100 + ROADS)
    return Roads(
        names={n: f"Road {n}" for n in numbers},
        places={n: (76.2, 10.5) for n in numbers},
        ends={n: (n, n + 1) for n in numbers},
    )


@pytest.fixture
def incident_day() -> pd.DataFrame:
    """Road 104 is slow from 11:00 to 11:45, road 105 as well, and road 107 without a cause."""
    day = make_day(50)
    for road, start, end in ((104, 660, 705), (105, 675, 720), (107, 900, 945)):
        chosen = (day["segment_id"] == road) & day["minute"].between(start, end - 1)
        day.loc[chosen, ["speed_ratio", "speed_kmh"]] *= 0.3
    return day


def describe(segment: int, start: int, end: int) -> dict:
    return {"kind": "blocked_lane", "segment_id": segment, "start": start, "end": end}


@pytest.fixture
def summary() -> dict:
    return {
        "version": "test",
        "incident_days": {"50": [describe(104, 660, 705), describe(102, 800, 830)]},
    }


def test_incidents_are_found_missed_and_told_apart_from_false_alerts(
    normal, roads, incident_day, summary
) -> None:
    results, listed = evaluate(normal, incident_day, summary, roads)
    assert (results["found"], results["missed"], results["false"]) == (1, 1, 1)
    first, second = results["incidents"]
    assert first["found"] and first["at_the_road"] and first["delay_minutes"] == 30
    assert first["lowest_share_of_normal"] < 0.4
    assert not second["found"] and second["lowest_share_of_normal"] > 0.8

    alerts = {alert["roads"][0]["id"]: alert for alert in listed["alerts"]}
    assert set(alerts) == {104, 107}
    alert = alerts[104]
    assert [road["id"] for road in alert["roads"]] == [104, 105]
    assert (alert["simulated_day"], alert["start_minute"], alert["detected_minute"]) == (
        50,
        660,
        690,
    )
    assert alert["kind"] == "sudden_drop" and alert["level"] == "severe"
    assert "simulated days" in alert["reason"] and "accident" not in alert["reason"]
    assert len(alert["series"]["minutes"]) == len(MINUTES)


def test_the_limits_come_from_normal_days_only(normal, roads, incident_day, summary) -> None:
    results, _ = evaluate(normal, incident_day, summary, roads)
    calm = make_day(50)
    others, _ = evaluate(normal, calm, summary, roads)
    assert results["limits"] == others["limits"] and results["compared"] == others["compared"]


def test_usual_congestion_raises_no_alert(normal, roads) -> None:
    settings = SimulatedSettings()
    days = arrange(normal, settings.few_vehicles)
    for day in range(len(days.seeds)):
        others = learn_normal(
            days.choose([n for n in range(len(days.seeds)) if n != day]), settings
        )
        assert find_events(days.ratio[day], others, LIMITS, settings) == []


def test_alerts_do_not_depend_on_later_intervals(normal, incident_day) -> None:
    settings = SimulatedSettings()
    days = arrange(normal, settings.few_vehicles)
    profile = learn_normal(days, settings)
    ratio = arrange(incident_day, settings.few_vehicles, days.segments).ratio[0]
    row = int((690 - 360) / 15)
    changed = ratio.copy()
    changed[row + 1 :] = 0.1
    first, second = (
        {(e.column, e.kind, e.start, e.detected) for e in find_events(r, profile, LIMITS, settings)}
        for r in (ratio, changed)
    )
    assert {e for e in first if e[3] <= row} == {e for e in second if e[3] <= row}


def test_roads_with_few_vehicles_are_not_judged(normal) -> None:
    few = normal.assign(vehicles=np.where(normal["segment_id"] == 103, 2.0, 20.0))
    profile = learn_normal(arrange(few, 5), SimulatedSettings())
    assert np.isnan(profile.median[:, 3]).all() and np.isfinite(profile.median[:, 2]).all()


def test_one_slow_interval_is_not_enough(normal) -> None:
    settings = SimulatedSettings()
    days = arrange(normal, settings.few_vehicles)
    profile = learn_normal(days, settings)
    ratio = days.ratio[0].copy()
    ratio[20, 4] = 0.2
    assert find_events(ratio, profile, LIMITS, settings) == []
    ratio[21, 4] = 0.2
    (event,) = find_events(ratio, profile, LIMITS, settings)
    assert (event.column, event.start, event.detected, event.end) == (4, 20, 21, 22)


def test_a_road_that_fluctuates_needs_a_larger_loss(normal) -> None:
    """Road 106 is slow in some intervals of normal days, as at a signal."""
    rows = normal.copy()
    chosen = (rows["segment_id"] == 106) & (rows["minute"] % 120 == 0)
    rows.loc[chosen, "speed_ratio"] *= 0.45
    settings = SimulatedSettings()
    days = arrange(rows, settings.few_vehicles)
    profile = learn_normal(days, settings)
    ratio = days.ratio[0].copy()
    ratio[21:23, [4, 6]] = 0.5
    assert {e.column for e in find_events(ratio, profile, LIMITS, settings)} == {4}


def test_limits_find_artificial_slowdowns_with_few_false_alerts(
    normal, roads, incident_day, summary
) -> None:
    # The invented network is small, so more slowdowns would overlap.
    settings = SimulatedSettings(slowdowns=9)
    results, _ = evaluate(normal, incident_day, summary, roads, settings=settings)
    best = results["compared"][0]
    assert best["false_alerts_per_day"] <= SimulatedSettings().accepted_alerts
    assert best["slowdowns_found"] == max(r["slowdowns_found"] for r in results["compared"])
    assert best["slowdowns_found"] > 0.5


def test_the_number_of_normal_days_is_checked(normal, roads, incident_day, summary) -> None:
    results, _ = evaluate(normal, incident_day, summary, roads)
    assert [row["days"] for row in results["days_needed"]] == [3, 5]


def test_an_incident_day_is_never_a_normal_day(normal, roads, summary) -> None:
    with pytest.raises(AlertsError, match="must not be part"):
        evaluate(normal, make_day(1), summary, roads)


def test_the_middle_of_a_road_lies_on_it() -> None:
    points = [(76.0, 10.0), (76.0, 10.2), (76.2, 10.2)]
    values = [value for point in points for value in point]
    path = struct.pack("<BIII6d", 1, 0x20000002, 4326, 3, *values).hex()
    assert read_middle(path) == pytest.approx((76.0, 10.2))
