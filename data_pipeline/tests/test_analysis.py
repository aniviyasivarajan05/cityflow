import numpy as np
import pandas as pd
import pytest

from data_pipeline.analysis import (
    analyse,
    calculate_autocorrelation,
    calculate_free_flow,
    calculate_seasonality,
    calculate_trend,
    compare_day_groups,
)
from data_pipeline.config import Rules
from data_pipeline.dataset import KMH_PER_MPH
from data_pipeline.storage.parquet import Readings

RULES = Rules(free_flow_min_nights=1)
KMH_60 = 60 * KMH_PER_MPH


def build_readings(
    start: str, days: int, usable: np.ndarray | None = None
) -> Readings:
    """One sensor at 60 mph that slows to 30 mph from 08:00 to 09:00 on weekdays."""
    local = pd.date_range(
        start, periods=days * 288, freq="5min", tz="America/Los_Angeles"
    )
    slow = (local.hour == 8) & (local.day_of_week < 5)
    speed = np.where(slow, 30.0, 60.0)[:, None]
    shape = speed.shape
    usable = np.ones(shape, dtype=bool) if usable is None else usable
    return Readings(
        index=local.tz_convert("UTC"),
        sensor_ids=["1001"],
        speed=speed,
        usable_target=usable,
        duplicated=np.zeros(shape, dtype=bool),
        quality={"observed": usable, "filled": ~usable, "missing": ~usable & False},
    )


def test_free_flow_is_the_percentile_of_low_traffic_hours() -> None:
    hours = np.repeat(np.arange(24), 12)
    speeds = np.full((288, 2), 20.0)
    night = (hours >= 22) | (hours < 5)
    speeds[night, 0] = np.arange(1, 85)
    speeds[night, 1] = np.nan

    free_flow = calculate_free_flow(speeds, hours, RULES)

    # Between the 70th and 71st of 84 values: 1 + 0.85 * 83
    assert free_flow[0] == pytest.approx(71.55)
    assert np.isnan(free_flow[1])


def test_speeds_and_congestion_per_hour() -> None:
    analysis = analyse(build_readings("2017-01-02", 14), RULES)

    network = analysis.network_hours
    rush = network[(network["local_hour"] == 8) & (network["iso_weekday"] <= 5)]
    rest = network.drop(rush.index)
    assert len(rush) == 10
    assert (rush["congested_readings"] == 12).all()
    assert rush["speed_sum_kmh"].to_numpy() == pytest.approx(12 * KMH_60 / 2)
    assert (rest["congested_readings"] == 0).all()
    assert analysis.sensors["free_flow_kmh"].tolist() == [round(KMH_60, 2)]

    comparison = analysis.results["weekday_weekend"]
    assert (comparison["weekdays"], comparison["weekend_days"]) == (10, 4)
    assert comparison["speed_kmh"]["difference"] == pytest.approx(-KMH_60 / 2 / 24)
    assert comparison["congestion_rate"]["weekday"] == pytest.approx(1 / 24)


def test_speed_at_the_threshold_is_not_congested() -> None:
    readings = build_readings("2017-01-02", 7)

    at_limit = analyse(readings, Rules(free_flow_min_nights=1, congestion_ratio=0.5))
    above = analyse(readings, Rules(free_flow_min_nights=1, congestion_ratio=0.51))

    assert at_limit.daily["congested_readings"].sum() == 0
    assert above.daily["congested_readings"].sum() == 5 * 12


def test_unusable_readings_never_contribute() -> None:
    usable = np.ones((7 * 288, 1), dtype=bool)
    usable[8 * 12 : 8 * 12 + 6] = False
    readings = build_readings("2017-01-02", 7, usable)
    readings.speed[8 * 12 : 8 * 12 + 6] = 1.0

    analysis = analyse(readings, RULES)

    hour = analysis.hourly.iloc[8]
    assert (hour["analysed_readings"], hour["congested_readings"]) == (6, 6)
    assert (hour["mean_speed_mph"], hour["min_speed_mph"]) == (30, 30)
    day = analysis.daily.iloc[0]
    assert (day["analysed_readings"], day["total_readings"]) == (282, 288)
    assert analysis.speed_bins["readings"].sum() == 7 * 288 - 6


def test_local_days_follow_the_clock_change() -> None:
    analysis = analyse(build_readings("2017-03-11", 3), RULES)

    assert analysis.daily["total_readings"].tolist()[:2] == [288, 276]
    network = analysis.network_hours
    sunday = network[network["local_date"] == "2017-03-12"]
    assert sunday["local_hour"].tolist() == [0, 1, *range(3, 24)]
    assert set(sunday["iso_weekday"]) == {7}


def test_sensor_without_free_flow_is_left_out() -> None:
    analysis = analyse(build_readings("2017-01-02", 3), Rules())

    assert analysis.results["readings"]["analysed"] == 0
    assert analysis.results["readings"]["sensors_without_free_flow"] == 1
    assert analysis.hourly["mean_speed_mph"].isna().all()


def test_interval_is_based_on_days() -> None:
    weekdays = np.array([10.0, 12.0] * 50)
    weekends = np.array([20.0, 22.0] * 20)

    result = compare_day_groups(weekdays, weekends)

    assert (result["weekday"], result["weekend"], result["difference"]) == (11, 21, -10)
    # Standard error of the difference: sqrt(1 / 100 + 1 / 40)
    margin = 1.96 * np.sqrt(1 / 100 + 1 / 40)
    low, high = result["interval"]
    assert low == pytest.approx(-10 - margin, abs=0.03)
    assert high == pytest.approx(-10 + margin, abs=0.03)


def test_identical_days_give_an_interval_without_width() -> None:
    result = compare_day_groups(np.full(10, 5.0), np.full(4, 7.0))

    assert result["interval"] == [-2, -2]


def test_trend_is_separate_from_the_weekday() -> None:
    days = np.arange(70)
    weekdays = days % 7 + 1

    trend = calculate_trend(100 + 0.1 * days - 8 * (weekdays <= 5), weekdays)

    assert trend["change_per_30_days"] == pytest.approx(3)
    assert trend["interval"] == pytest.approx([3, 3])


def test_seasonality_of_a_regular_pattern() -> None:
    rows = np.arange(24 * 7 * 6)
    hours, weekdays = rows % 24, rows // 24 % 7 + 1
    daily = 10 * np.sin(2 * np.pi * hours / 24)

    regular = calculate_seasonality(daily, hours, weekdays)
    noise = np.random.default_rng(1).normal(size=len(rows))
    random = calculate_seasonality(noise, hours, weekdays)

    assert regular["daily_strength"] == pytest.approx(1)
    assert regular["daily_range"] == pytest.approx(20)
    assert random["daily_strength"] < 0.1


def test_autocorrelation_of_known_series() -> None:
    alternating = np.tile([1.0, -1.0], 50)
    assert calculate_autocorrelation(alternating, 1) == pytest.approx(-1)
    assert calculate_autocorrelation(alternating, 2) == pytest.approx(1)

    with_gap = alternating.copy()
    with_gap[10] = np.nan
    assert calculate_autocorrelation(with_gap, 2) == pytest.approx(1)
    assert calculate_autocorrelation(np.ones(10), 1) is None
