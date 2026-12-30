from collections.abc import Callable

import numpy as np
import pandas as pd

from data_pipeline.cleaning import FILL_LIMIT, CleanData, Issue, Quality, split
from data_pipeline.cleaning import clean as clean_with_rules
from data_pipeline.config import Rules

MakeSpeeds = Callable[[str, int], pd.DataFrame]
FLAT_LIMIT = Rules().flat_limit_readings


def clean(speeds: pd.DataFrame, rules: Rules = Rules()) -> CleanData:
    return clean_with_rules(speeds, rules)


def test_short_gap_takes_the_previous_reading(make_speeds: MakeSpeeds) -> None:
    speeds = make_speeds("2017-01-02", 24)
    speeds.iloc[10 : 10 + FILL_LIMIT, 0] = [np.nan, 0, 150]
    original = speeds.copy()

    data = clean(speeds)

    gap = slice(10, 10 + FILL_LIMIT)
    assert set(data.speed[gap, 0]) == {speeds.iloc[9, 0]}
    assert list(data.issue[gap, 0]) == [Issue.missing, Issue.zero, Issue.out_of_range]
    assert set(data.quality[gap, 0]) == {Quality.filled}
    np.testing.assert_array_equal(data.source, original.to_numpy())
    pd.testing.assert_frame_equal(speeds, original)


def test_long_gap_stays_missing(make_speeds: MakeSpeeds) -> None:
    speeds = make_speeds("2017-01-02", 24)
    speeds.iloc[10 : 11 + FILL_LIMIT, 0] = np.nan

    data = clean(speeds)

    gap = slice(10, 11 + FILL_LIMIT)
    assert np.isnan(data.speed[gap, 0]).all()
    assert set(data.quality[gap, 0]) == {Quality.missing}


def test_gap_at_the_start_is_not_filled_from_the_future(
    make_speeds: MakeSpeeds,
) -> None:
    speeds = make_speeds("2017-01-02", 24)
    speeds.iloc[0, 0] = np.nan

    assert np.isnan(clean(speeds).speed[0, 0])


def test_every_change_is_flagged(make_speeds: MakeSpeeds) -> None:
    speeds = make_speeds("2017-01-02", 288)
    rng = np.random.default_rng(1)
    speeds = speeds.mask(rng.random(speeds.shape) < 0.2)
    speeds = speeds.mask(rng.random(speeds.shape) < 0.1, 0)

    data = clean(speeds)

    unchanged = data.speed == data.source
    np.testing.assert_array_equal(unchanged, data.quality == Quality.observed)
    np.testing.assert_array_equal(unchanged, data.issue == Issue.none)


def test_later_readings_never_change_earlier_values(make_speeds: MakeSpeeds) -> None:
    speeds = make_speeds("2017-01-02", 200)
    speeds.iloc[40:42, 0] = 0
    speeds.iloc[60:90, 1] = 65
    changed = speeds.copy()
    changed.iloc[120:] = 20.5

    np.testing.assert_array_equal(clean(speeds).speed[:120], clean(changed).speed[:120])


def test_absent_times_become_missing_rows(make_speeds: MakeSpeeds) -> None:
    speeds = make_speeds("2017-01-02", 24)

    data = clean(speeds.drop(speeds.index[8:18]))

    assert len(data.index) == 24
    assert (data.quality[8:18] == Quality.missing).all()
    assert (data.quality[18:] == Quality.observed).all()


def test_stuck_value_is_dropped_after_an_hour(make_speeds: MakeSpeeds) -> None:
    speeds = make_speeds("2017-01-02 10:00", 48)
    speeds.iloc[10 : 11 + FLAT_LIMIT, 0] = 65

    data = clean(speeds)

    last = 10 + FLAT_LIMIT
    assert (data.quality[10:last, 0] == Quality.observed).all()
    # One stuck reading is a short gap, but filling it would restore the stuck value.
    assert data.issue[last, 0] == Issue.flat
    assert data.quality[last, 0] == Quality.missing
    assert data.quality[last + 1, 0] == Quality.observed


def test_congestion_is_kept(make_speeds: MakeSpeeds) -> None:
    speeds = make_speeds("2017-01-02", 48)
    speeds.iloc[20:30, 0] = [35, 12.1, 5.2, 3, 4.4, 4.4, 6, 9.7, 22, 41]

    data = clean(speeds)

    np.testing.assert_array_equal(data.speed, speeds.to_numpy())


def test_copied_day_is_marked_but_kept(make_speeds: MakeSpeeds) -> None:
    speeds = make_speeds("2017-01-02", 576)
    speeds.iloc[288:, 1] = speeds.iloc[:288, 1].to_numpy()

    data = clean(speeds)

    assert data.duplicated[288:, 1].all()
    assert data.duplicated.sum() == 288
    np.testing.assert_array_equal(data.speed, speeds.to_numpy())


def test_flat_limit_is_configurable(make_speeds: MakeSpeeds) -> None:
    speeds = make_speeds("2017-01-02 10:00", 60)
    speeds.iloc[10:40, 0] = 65

    removed = {
        hours: int((clean(speeds, Rules(flat_limit_hours=hours)).issue != 0).sum())
        for hours in (1, 2, 3)
    }

    assert removed == {1: 18, 2: 6, 3: 0}


def test_steady_night_traffic_is_kept(make_speeds: MakeSpeeds) -> None:
    speeds = make_speeds("2017-01-02 18:00", 288)
    night = slice(60, 144)  # 23:00 to 06:00
    speeds.iloc[night, 0] = 65
    speeds.iloc[night, 1] = 30

    data = clean(speeds)

    assert (data.quality[night, 0] == Quality.observed).all()
    # An unchanged low speed is not free flow, so it is treated as a fault.
    assert (data.issue[night, 1][FLAT_LIMIT:] == Issue.flat).all()


def test_value_stuck_since_the_day_is_removed_at_night(make_speeds: MakeSpeeds) -> None:
    speeds = make_speeds("2017-01-02 18:00", 288)
    speeds.iloc[36:100, 0] = 65  # From 21:00, before the night begins

    data = clean(speeds)

    assert (data.issue[36 + FLAT_LIMIT : 100, 0] == Issue.flat).all()


def test_night_value_that_lasts_into_the_day_is_removed_from_morning(
    make_speeds: MakeSpeeds,
) -> None:
    speeds = make_speeds("2017-01-02 18:00", 288)
    speeds.iloc[84:200, 0] = 65  # From 01:00

    data = clean(speeds)

    morning = 13 * 12
    assert (data.issue[84:morning, 0] == Issue.none).all()
    assert (data.issue[morning:200, 0] == Issue.flat).all()


def test_splits_follow_each_other_without_overlap() -> None:
    index = pd.date_range("2017-01-01", periods=1000, freq="5min", tz="UTC")

    periods = split(index)

    assert [p["readings_per_sensor"] for p in periods.values()] == [700, 100, 200]
    assert periods["train"]["start_utc"] == index[0].isoformat()
    assert periods["test"]["end_utc"] == index[-1].isoformat()
    for before, after in (("train", "validation"), ("validation", "test")):
        gap = pd.Timestamp(periods[after]["start_utc"]) - pd.Timestamp(
            periods[before]["end_utc"]
        )
        assert gap == pd.Timedelta("5min")
