from dataclasses import replace

import numpy as np

from alerts.profiles import DAY_TYPE_LABELS, SCHEMES, get_day_types, learn_profile, pick_quantile
from alerts.readings import build_stream, judge_readings
from data_pipeline.config import Rules

DAY = 288


def test_the_normal_speed_follows_the_type_and_time_of_day(historical) -> None:
    profile = historical.profile
    calendar = historical.stream.calendar
    hour = calendar.hour[: len(historical.stream.index)]
    rush = np.flatnonzero((hour == 17) & (calendar.weekday[: len(hour)] == 1))[-1]
    sunday = np.flatnonzero((hour == 17) & (calendar.weekday[: len(hour)] == 6))[-1]
    normal = profile.look_up("median", calendar, slice(None))
    congested = profile.look_up("congested", calendar, slice(None))
    assert abs(normal[rush, 0] - 45) < 3 and congested[rush, 0] > 0.95
    assert abs(normal[sunday, 0] - 105) < 3 and congested[sunday, 0] < 0.2


def test_validation_and_test_readings_do_not_change_the_profile(history, historical) -> None:
    panel, _ = history
    speed = panel.speed.copy()
    speed[panel.periods["train"][1] :] = 20
    for scheme in SCHEMES:
        first = learn_profile(panel, scheme)
        second = learn_profile(panel.with_speed(speed), scheme)
        for name in ("median", "spread", "low", "congested", "free_flow"):
            np.testing.assert_array_equal(getattr(first, name), getattr(second, name))


def test_single_incidents_hardly_change_the_profile(history) -> None:
    panel, _ = history
    speed = panel.speed.copy()
    speed[10 * DAY : 11 * DAY] = 15
    normal, other = learn_profile(panel, "two"), learn_profile(panel.with_speed(speed), "two")
    assert np.nanmax(np.abs(normal.median - other.median)) < 2


def test_a_sensor_with_few_readings_has_no_profile(history) -> None:
    panel, _ = history
    speed = panel.speed.copy()
    speed[: panel.periods["train"][1] - 3 * DAY, 2] = np.nan
    profile = learn_profile(panel.with_speed(speed), "two")
    assert np.isnan(profile.median[:, :, 2]).all()
    assert np.isfinite(profile.median[:, :, 1]).all()


def test_public_holidays_count_like_sundays(history) -> None:
    calendar = history[0].calendar
    for scheme, types in SCHEMES.items():
        found = get_day_types(calendar, scheme)
        assert calendar.holiday.any()
        assert (found[calendar.holiday] == types[6]).all()
        assert len(DAY_TYPE_LABELS[scheme]) == max(types) + 1


def test_quantiles_ignore_missing_values() -> None:
    values = np.sort(np.array([[1, 5], [2, np.nan], [3, 7], [np.nan, np.nan]]), axis=0)
    count = np.isfinite(values).sum(axis=0)
    np.testing.assert_allclose(
        pick_quantile(values, count, 0.5), np.nanmedian(values, axis=0)
    )


def test_missing_and_stuck_readings_are_told_apart_without_later_readings(history) -> None:
    panel, source = history
    hours = panel.calendar.hour[: len(source)]
    speed, missing, stuck = judge_readings(source, hours, Rules())
    lost, fixed = 82 * DAY + 60, 80 * DAY + 60
    assert missing[lost : lost + 12, 1].all() and not missing[lost + 12, 1]
    # The first hour cannot be recognised.
    assert not stuck[fixed : fixed + 12, 0].any() and stuck[fixed + 12 : fixed + 48, 0].all()
    assert np.isnan(speed[missing | stuck]).all()
    for end in (lost + 3, fixed + 20):
        part = judge_readings(source[:end], hours[:end], Rules())
        np.testing.assert_array_equal(part[1], missing[:end])
        np.testing.assert_array_equal(part[2], stuck[:end])


def test_the_replay_keeps_values_that_the_pipeline_removed_later(history) -> None:
    panel, source = history
    stream = build_stream(panel, source)
    assert np.isfinite(stream.received[80 * DAY + 90, 0])
    assert np.isnan(stream.speed[80 * DAY + 90, 0])
    assert not stream.examined[85 * DAY + 5, 5]
    assert stream.examined.sum() == stream.examined.size - DAY
    assert replace(stream).version == "synthetic"
