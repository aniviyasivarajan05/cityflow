import numpy as np
import pytest

from deep_learning.comparison import add_by_day, choose, combine, compare_days


def test_equal_errors_make_no_difference():
    errors = np.array([3.0, 5.0, 4.0])
    result = compare_days(errors, errors)
    assert result["improvement"] == 0 and result["interval"] == [0, 0]
    assert result["verdict"] == "not_clear" and result["days_better"] == 0


def test_a_constant_advantage_is_clear_in_both_directions():
    reference = np.random.default_rng(1).uniform(50, 150, 30)
    better, worse = (compare_days(share * reference, reference) for share in (0.9, 1.1))
    assert better["verdict"] == "better" and better["improvement"] == pytest.approx(10)
    assert better["interval"] == pytest.approx([10, 10])
    assert worse["verdict"] == "worse" and better["days_better"] == 30


def test_an_advantage_from_one_day_is_not_clear():
    reference = np.full(30, 100.0)
    model = reference + 1
    model[4] = 20
    result = compare_days(model, reference)
    assert result["improvement"] > 0
    assert result["verdict"] == "not_clear" and result["days_better"] == 1


def test_days_are_resampled_as_blocks():
    """Splitting days into more windows of the same size must not narrow the interval."""
    rng = np.random.default_rng(2)
    daily = rng.normal(0, 10, 20)
    widths = []
    for windows in (10, 1_000):
        days = np.repeat(np.arange(20), windows)
        model = add_by_day((100 + daily)[days], days, 20)
        low, high = compare_days(model, add_by_day(np.full(len(days), 100.0), days, 20))["interval"]
        widths.append(high - low)
    assert widths[0] == pytest.approx(widths[1])


def test_days_without_windows_are_left_out():
    result = compare_days(np.array([1.0, 0, 2]), np.array([2.0, 0, 4]))
    assert result["days"] == 2 and result["improvement"] == pytest.approx(50)


def test_figures_are_averaged_with_their_spread():
    runs = [{"all": {"windows": 9, "mae": mae}, "levels": {"free": None}} for mae in (1.0, 2.0, 3)]
    assert combine(runs) == {
        "all": {"windows": 9, "mae": 2, "mae_spread": 1},
        "levels": {"free": None},
    }


def test_the_current_model_stays_unless_another_is_clearly_better():
    def row(improvement, verdict):
        return {"improvement": improvement, "verdict": verdict}

    unclear = {"gru": row(5, "not_clear"), "tcn": row(-3, "worse")}
    assert choose(unclear) == "xgboost"
    assert choose(unclear | {"transformer": row(1, "better")}) == "transformer"
    assert choose({"gru": row(1, "better"), "tcn": row(2, "better")}) == "tcn"
