import numpy as np
import pandas as pd
import pytest

from data_pipeline.dataset import READINGS_PER_DAY
from forecasting.config import LONGEST_HORIZON, LOOKBACK
from forecasting.datasets import (
    build_calendar,
    build_folds,
    build_network,
    find_windows,
    list_training_windows,
    list_windows,
    sample,
)

FREE_FLOW = np.full(4, 105.0)


def test_calendar_uses_local_time_and_public_holidays():
    # Memorial Day, 29 May 2017, begins at 07:00 UTC in California.
    index = pd.date_range("2017-05-29 06:55", periods=2, freq="5min", tz="UTC")
    calendar = build_calendar(index)

    assert calendar.holiday[:2].tolist() == [False, True]
    assert calendar.weekday[:2].tolist() == [6, 0]
    assert calendar.hour[1] == 0
    assert len(calendar.slot) == 2 + LONGEST_HORIZON


def test_windows_stay_inside_one_period(panel):
    usable = find_windows(panel, FREE_FLOW)

    for start, end in panel.periods.values():
        rows = list_windows(usable, start, end).rows
        assert rows.min() >= start + LOOKBACK - 1
        assert rows.max() + LONGEST_HORIZON < end


def test_windows_need_usable_targets_inputs_and_free_flow(panel):
    speed = np.full(panel.speed.shape, 100, dtype=np.float32)
    duplicated = np.zeros(speed.shape, dtype=bool)
    speed[1000, 0] = np.nan
    speed[2000 - LOOKBACK : 2000, 1] = np.nan
    duplicated[3000, 2] = True
    changed = panel.with_speed(speed)
    object.__setattr__(changed, "duplicated", duplicated)
    speed[3000, 2] = np.nan
    usable = find_windows(changed, np.array([105, 105, 105, np.nan]))

    # A missing reading is no target but may be missing from the inputs.
    assert not usable[1000 - LONGEST_HORIZON : 1000, 0].any()
    assert usable[1000, 0]
    # The whole last hour is missing only once its last reading is.
    assert not usable[1999, 1] and usable[2000, 1]
    assert not usable[3000 - LONGEST_HORIZON : 3000 + LOOKBACK, 2].any()
    assert usable[3000 + LOOKBACK, 2]
    assert not usable[:, 3].any()


def test_folds_train_only_on_earlier_targets(panel, settings):
    usable = find_windows(panel, FREE_FLOW)
    folds = build_folds(panel, usable, settings)

    assert len(folds) == settings.folds
    for before, after in folds:
        assert before.rows.max() + LONGEST_HORIZON < after.rows.min()
        assert after.rows.max() < panel.periods["train"][1]
        assert after.rows.max() - after.rows.min() < settings.fold_days * READINGS_PER_DAY


def test_training_windows_start_after_the_warm_up(panel, settings):
    windows = list_training_windows(panel, find_windows(panel, FREE_FLOW), settings)

    assert windows.rows.min() >= settings.warm_up_readings


def test_sample_is_repeatable_and_ordered(panel):
    windows = list_windows(find_windows(panel, FREE_FLOW), 0, 5000)
    first, second = sample(windows, 500, 7), sample(windows, 500, 7)

    assert (first.rows == second.rows).all() and (first.columns == second.columns).all()
    assert len(first) == 500 and (np.diff(first.rows) >= 0).all()


def test_neighbours_follow_the_direction_of_travel():
    ids = ["1", "2", "3", "4"]
    sensors = pd.DataFrame(
        {"sensor_id": ids, "freeway": 101, "direction": ["N", "N", "N", "S"], "lanes": 4}
    )
    connections = pd.DataFrame(
        {
            "from_sensor_id": ["1", "2", "1", "4"],
            "to_sensor_id": ["2", "3", "3", "3"],
            "weight": [0.9, 0.8, 0.4, 1.0],
        }
    )
    network = build_network(ids, sensors, connections)

    # Sensor 4 is closest but belongs to the opposite direction.
    assert network.upstream[2].tolist() == [1, 0, -1]
    assert network.downstream[0].tolist() == [1, 2, -1]
    assert network.upstream[0].tolist() == [-1, -1, -1]


@pytest.mark.parametrize("count", [0, 3])
def test_sample_keeps_small_sets(panel, count):
    windows = list_windows(find_windows(panel, FREE_FLOW), 0, 5000)[slice(0, count)]
    assert len(sample(windows, 10, 1)) == count
