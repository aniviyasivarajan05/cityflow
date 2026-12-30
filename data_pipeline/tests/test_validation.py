from collections.abc import Callable
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from data_pipeline.config import Rules
from data_pipeline.dataset import KMH_PER_MPH
from data_pipeline.errors import PipelineError
from data_pipeline.sources import RawData
from data_pipeline.timezones import to_utc
from data_pipeline.validation import Finding
from data_pipeline.validation import validate as validate_with_rules

MakeSpeeds = Callable[[str, int], pd.DataFrame]
MakeRaw = Callable[[pd.DataFrame], RawData]


def validate(raw: RawData) -> list[Finding]:
    return validate_with_rules(raw, Rules())


def by_check(findings: list[Finding]) -> dict[str, Finding]:
    return {finding.check: finding for finding in findings}


def without_skipped_hour(speeds: pd.DataFrame) -> pd.DataFrame:
    index = pd.DatetimeIndex(speeds.index)
    skipped = (index >= "2017-03-12 02:00") & (index < "2017-03-12 03:00")
    return speeds[~skipped]


def test_spring_change_is_continuous_in_utc(
    make_speeds: MakeSpeeds, make_raw: MakeRaw
) -> None:
    speeds = without_skipped_hour(make_speeds("2017-03-11 12:00", 432))

    findings = by_check(validate(make_raw(speeds)))

    assert findings["daylight saving"].level == "ok"
    assert findings["daylight saving"].details["readings"] == 276
    assert findings["gaps"].details["missing_times"] == 0
    utc = to_utc(pd.DatetimeIndex(["2017-03-12 01:55", "2017-03-12 03:00"]))
    assert list(utc.strftime("%H:%M")) == ["09:55", "10:00"]


def test_reading_in_the_skipped_hour_is_critical(
    make_speeds: MakeSpeeds, make_raw: MakeRaw
) -> None:
    with pytest.raises(PipelineError, match="time zone"):
        validate(make_raw(make_speeds("2017-03-12 00:00", 48)))


def test_reading_in_the_repeated_hour_is_critical() -> None:
    with pytest.raises(PipelineError, match="does not identify one moment"):
        to_utc(pd.DatetimeIndex(["2017-11-05 01:30"]))


def test_gaps_and_order_are_warnings(
    make_speeds: MakeSpeeds, make_raw: MakeRaw
) -> None:
    speeds = make_speeds("2017-01-02", 48)
    speeds = pd.concat([speeds.iloc[30:], speeds.iloc[:20]])

    findings = by_check(validate(make_raw(speeds)))

    assert findings["timestamp order"].level == "warning"
    assert findings["gaps"].details["missing_times"] == 10


def test_unusual_values_are_warnings(
    make_speeds: MakeSpeeds, make_raw: MakeRaw
) -> None:
    speeds = make_speeds("2017-01-02", 288)
    speeds.iloc[5, 0] = np.nan
    speeds.iloc[6, :] = 0
    speeds.iloc[7, 1] = 140
    speeds.iloc[100:130, 2] = 65

    findings = by_check(validate(make_raw(speeds)))

    assert findings["missing values"].details["count"] == 1
    assert findings["zeros"].details["count"] == 3
    assert findings["impossible speeds"].details["count"] == 1
    assert findings["flat readings"].details["count"] == 18
    assert findings["flat readings"].details["longest_run_readings"] == 30


def test_copied_days_are_reported(make_speeds: MakeSpeeds, make_raw: MakeRaw) -> None:
    speeds = make_speeds("2017-01-02", 3 * 288)
    speeds.iloc[576:, 1] = speeds.iloc[:288, 1].to_numpy()

    details = by_check(validate(make_raw(speeds)))["copied days"].details

    assert (details["sensor_days"], details["sensors"]) == (1, 1)


def test_speeds_in_kmh_are_refused(make_speeds: MakeSpeeds, make_raw: MakeRaw) -> None:
    with pytest.raises(PipelineError, match="speed unit"):
        validate(make_raw(make_speeds("2017-01-02", 288) * KMH_PER_MPH))


def test_duplicate_time_is_critical(make_speeds: MakeSpeeds, make_raw: MakeRaw) -> None:
    speeds = make_speeds("2017-01-02", 12)
    with pytest.raises(PipelineError, match="more than once"):
        validate(make_raw(pd.concat([speeds, speeds.iloc[:1]])))


def test_different_sensors_are_critical(
    make_speeds: MakeSpeeds, make_raw: MakeRaw
) -> None:
    raw = make_raw(make_speeds("2017-01-02", 12))
    with pytest.raises(PipelineError, match="different sensors.*1003"):
        validate(replace(raw, sensors=raw.sensors.query("sensor_id != '1003'")))


def test_missing_column_is_critical(make_speeds: MakeSpeeds, make_raw: MakeRaw) -> None:
    raw = make_raw(make_speeds("2017-01-02", 12))
    with pytest.raises(PipelineError, match="Latitude"):
        validate(replace(raw, sensors=raw.sensors.drop(columns="Latitude")))
