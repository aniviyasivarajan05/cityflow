import numpy as np
import pytest

from forecasting.audit import build_all, scramble
from forecasting.baselines import predict_baselines
from forecasting.config import HORIZONS
from forecasting.datasets import Windows
from forecasting.features import (
    COMMON_NAMES,
    FEATURE_NAMES,
    FeatureBuilder,
    FeatureMatrix,
    build_statistics,
)


def make_windows(rows, columns) -> Windows:
    return Windows(np.array(rows, np.int32), np.array(columns, np.int32))


def get_row(panel, row, column, horizon=3) -> dict[str, float]:
    builder = FeatureBuilder(panel, build_statistics(panel))
    matrix = FeatureMatrix(builder, make_windows([row], [column]), 10)
    return dict(zip(FEATURE_NAMES, matrix.set_horizon(horizon)[0].tolist(), strict=True))


@pytest.mark.parametrize("day", [30, 45, 65, 80])
def test_future_values_change_no_feature(panel, day):
    row = day * 288 + 100
    windows = make_windows([row] * 4, range(4))
    later = np.arange(row + 1, len(panel.speed))

    before = build_all(panel, windows)
    np.testing.assert_array_equal(before, build_all(scramble(panel, later, 3), windows))
    # The same comparison notices a change of the current reading.
    changed = build_all(scramble(panel, np.array([row]), 3), windows)
    assert (before[:, :, 0] != changed[:, :, 0]).any()


def test_statistics_ignore_validation_and_test_data(panel):
    original = build_statistics(panel)
    later = np.arange(panel.periods["train"][1], len(panel.speed))
    after = build_statistics(scramble(panel, later, 3))

    np.testing.assert_array_equal(original.profile, after.profile)
    np.testing.assert_array_equal(original.free_flow, after.free_flow)


def test_recent_values(panel):
    speed = np.full(panel.speed.shape, 100, dtype=np.float32)
    row = 40 * 288
    speed[row - 11 : row + 1, 1] = [40, 50, 60, 70, 80, 90, 90, 90, 90, 60, 66, np.nan]
    speed[row, 0] = 80
    speed[row, 2] = np.nan
    speed[row - 1, 2] = 70
    features = get_row(panel.with_speed(speed), row, 1)

    assert features["latest_speed"] == 66
    assert features["latest_age_minutes"] == 5
    assert np.isnan(features["speed_0_min_ago"])
    assert features["speed_55_min_ago"] == 40
    assert features["mean_15"] == 63
    assert (features["min_60"], features["max_60"]) == (40, 90)
    assert features["observed_60"] == 11
    assert features["change_15"] == 66 - 90
    assert features["upstream_nearest_speed"] == 80
    assert features["downstream_nearest_speed"] == 70
    assert features["upstream_missing_share"] == pytest.approx(2 / 3)


def test_duplicated_neighbours_are_missing(panel):
    row = 40 * 288
    speed = panel.speed.copy()
    speed[row - 20 : row + 1, 0] = np.nan
    features = get_row(panel.with_speed(speed), row, 1)

    assert np.isnan(features["upstream_nearest_speed"])
    assert features["upstream_missing_share"] == 1


def test_profile_averages_earlier_weeks_only(panel):
    weeks = panel.calendar.week[: len(panel.speed), None]
    speed = np.broadcast_to(weeks, panel.speed.shape).astype(np.float32)
    statistics = build_statistics(panel.with_speed(speed.copy()))

    assert np.isnan(statistics.profile[0]).all()
    # Entry 5 contains weeks 0 to 4. The first week holds only its Sunday.
    assert statistics.profile[5, 100, 0] == np.mean([1, 2, 3, 4])
    assert statistics.profile[5, 6 * 288 + 100, 0] == np.mean([0, 1, 2, 3, 4])


def test_same_time_follows_the_local_clock(panel):
    builder = FeatureBuilder(panel, build_statistics(panel))
    calendar = panel.calendar
    # Clocks changed on 12 March 2017, so the days before and after it differ in UTC.
    rows = np.flatnonzero(calendar.date == np.datetime64("2017-03-14"))
    for days in (1, 7):
        earlier = builder.find_same_time(rows, days)
        np.testing.assert_array_equal(calendar.slot[earlier] % 288, calendar.slot[rows] % 288)
        np.testing.assert_array_equal(
            calendar.date[rows] - calendar.date[earlier], np.timedelta64(days, "D")
        )


def test_only_the_last_columns_depend_on_the_horizon(panel):
    builder = FeatureBuilder(panel, build_statistics(panel))
    windows = make_windows(range(9000, 9100), [0, 1, 2, 3] * 25)
    matrix = FeatureMatrix(builder, windows, 30)
    first, last = (matrix.set_horizon(horizon).copy() for horizon in (3, 24))
    whole = FeatureMatrix(builder, windows, 1000).set_horizon(24)

    common = len(COMMON_NAMES)
    np.testing.assert_array_equal(first[:, :common], last[:, :common])
    assert (first[:, common:] != last[:, common:]).any()
    np.testing.assert_array_equal(last, whole)
    with pytest.raises(ValueError, match="not a forecast horizon"):
        matrix.set_horizon(5)


def test_baselines_answer_every_window(panel):
    speed = panel.speed.copy()
    row = 70 * 288
    speed[row + 3 - 7 * 288, 0] = np.nan
    speed[row, 0] = 77
    builder = FeatureBuilder(panel.with_speed(speed), build_statistics(panel))
    windows = make_windows([row, row], [0, 1])
    forecasts, substitutes = predict_baselines(builder, windows, 3)

    assert forecasts["last_value"][0] == 77
    assert forecasts["last_week"][1] == speed[row + 3 - 7 * 288, 1]
    assert forecasts["last_week"][0] == forecasts["weekday_average"][0]
    assert substitutes == {"last_value": 0, "last_week": 1, "weekday_average": 0}
    for horizon in HORIZONS:
        for values in predict_baselines(builder, windows, horizon)[0].values():
            assert np.isfinite(values).all()
