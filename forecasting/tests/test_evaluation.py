import numpy as np
import pytest

from forecasting.evaluation import (
    check_residuals,
    compare,
    find_segments,
    summarise,
    summarise_interval,
)
from forecasting.intervals import apply_margins, calibrate, get_state


def test_metrics_have_known_values():
    result = summarise(np.array([50.0, 100.0]), np.array([53.0, 96.0]))

    assert result["mae"] == 3.5
    assert result["mae_mph"] == pytest.approx(3.5 / 1.609344)
    assert result["rmse"] == pytest.approx(np.sqrt(12.5))
    assert result["mape"] == pytest.approx(5)
    assert result["bias"] == -0.5
    assert summarise(np.array([]), np.array([])) == {"windows": 0}


def test_segments_use_the_target_time():
    segments = find_segments(
        actual=np.array([69.0, 70.0, 100.0, 100.0]),
        free_flow=np.full(4, 100.0),
        hour=np.array([7.0, 10.0, 18.9, 8.0]),
        weekday=np.array([0, 0, 4, 5]),
    )

    assert segments["congested"].tolist() == [True, False, False, False]
    assert segments["weekday_peak"].tolist() == [True, False, True, False]


def test_comparison_resamples_days():
    days = np.repeat(np.arange(10), 100)
    actual = np.zeros(1000)
    baseline = np.full(1000, 2.0)
    same = compare(actual, np.full(1000, 1.0), baseline, days)
    assert same["improvement"] == 50 and same["interval"] == [50, 50]
    assert (same["days"], same["days_better"]) == (10, 10)

    # One bad day widens the interval, however many readings it has.
    uneven = np.where(days == 0, 11.0, 1.0)
    result = compare(actual, uneven, baseline, days)
    assert result["improvement"] == pytest.approx(0)
    assert result["interval"][0] < -40 and result["interval"][1] == 50
    assert result["days_better"] == 9


def test_residuals_are_grouped():
    result = check_residuals(np.array([30.0, 95.0]), np.array([45.0, 93.0]), np.array([8.5, 8.0]))

    assert result["hour"][8] == {"windows": 2, "bias": 6.5, "mae": 8.5}
    assert result["hour"][9] is None
    assert result["actual_speed"][0]["bias"] == 15
    assert result["forecast_speed"][1]["bias"] == 15


def test_calibration_reaches_the_target_in_each_state():
    rng = np.random.default_rng(0)
    state = np.repeat([0, 1, 2], 20_000)
    spread = np.array([20.0, 8.0, 2.0])[state]
    actual = rng.normal(80, spread)
    point = np.full(len(state), 80.0)
    lower, upper = point - 3, point + 3
    margins = calibrate(actual, lower, upper, state)
    low, high = apply_margins(point, lower, upper, state, margins)

    # Narrow intervals are widened and wide ones narrowed.
    assert margins[0] > margins[1] > 0 > margins[2]
    for number in range(3):
        chosen = state == number
        coverage = summarise_interval(actual[chosen], low[chosen], high[chosen])["coverage"]
        assert coverage == pytest.approx(0.8, abs=0.01)


def test_intervals_contain_the_forecast_and_possible_speeds():
    low, high = apply_margins(
        np.array([50.0, 1.0]),
        np.array([52.0, 3.0]),
        np.array([60.0, 4.0]),
        np.array([2, 0]),
        np.array([5.0, 0.0, -20.0]),
    )

    assert low.tolist() == [50, 0]
    assert high.tolist() == [50, 9]


def test_state_uses_the_current_speed():
    assert get_state(np.array([69.0, 70, 89, 90]), np.full(4, 100.0)).tolist() == [0, 1, 1, 2]
