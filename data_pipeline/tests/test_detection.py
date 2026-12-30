from collections.abc import Callable

import numpy as np
import pandas as pd

from data_pipeline.config import Rules
from data_pipeline.detection import find_copied_days, mark_copied_days
from data_pipeline.flat_review import review_flat_readings

MakeSpeeds = Callable[[str, int], pd.DataFrame]
DAY = 288


def find(speeds: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    return find_copied_days(
        speeds.to_numpy(), pd.DatetimeIndex(speeds.index), list(speeds.columns)
    )


def test_ordinary_days_are_not_copies(make_speeds: MakeSpeeds) -> None:
    copies, shared = find(make_speeds("2017-01-02", 3 * DAY))

    assert (len(copies), shared) == (0, 0)


def test_later_copy_refers_to_the_earliest_source(make_speeds: MakeSpeeds) -> None:
    speeds = make_speeds("2017-01-02", 4 * DAY)
    for day in (2, 3):
        speeds.iloc[day * DAY : (day + 1) * DAY, 0] = speeds.iloc[:DAY, 0].to_numpy()

    copies, _ = find(speeds)
    marked = mark_copied_days(
        copies, pd.DatetimeIndex(speeds.index), list(speeds.columns)
    )

    assert list(copies["copied_day"].dt.day) == [4, 5]
    assert set(copies["source_day"].dt.day) == {2}
    assert not marked[: 2 * DAY].any()
    assert marked[2 * DAY :, 0].all()
    assert not marked[:, 1:].any()


def test_nearly_equal_day_is_a_copy(make_speeds: MakeSpeeds) -> None:
    speeds = make_speeds("2017-01-02", 2 * DAY)
    speeds.iloc[DAY:, 0] = speeds.iloc[:DAY, 0].to_numpy()
    speeds.iloc[DAY:, 1] = speeds.iloc[:DAY, 1].to_numpy()
    speeds.iloc[DAY + 5, 0] = 0
    speeds.iloc[DAY : DAY + 60, 1] += 1

    copies, _ = find(speeds)

    assert list(copies["sensor_id"]) == ["1001"]
    assert list(copies["match_percent"]) == [99.65]


def test_copy_is_found_when_clocks_go_forward(make_speeds: MakeSpeeds) -> None:
    speeds = make_speeds("2017-03-11", 2 * DAY)
    speeds.iloc[DAY:, 0] = speeds.iloc[:DAY, 0].to_numpy()
    index = pd.DatetimeIndex(speeds.index)
    speeds = speeds[(index < "2017-03-12 02:00") | (index >= "2017-03-12 03:00")]

    copies, _ = find(speeds)

    assert list(copies["match_percent"]) == [100]


def test_incomplete_day_is_not_a_copy(make_speeds: MakeSpeeds) -> None:
    speeds = make_speeds("2017-01-02", 2 * DAY)
    speeds.iloc[DAY:, 0] = speeds.iloc[:DAY, 0].to_numpy()
    speeds.iloc[DAY : DAY + 60, 0] = np.nan

    assert len(find(speeds)[0]) == 0


def test_copies_of_another_sensor(make_speeds: MakeSpeeds) -> None:
    speeds = make_speeds("2017-01-02", 2 * DAY)
    speeds.iloc[DAY:, 1] = speeds.iloc[:DAY, 0].to_numpy()
    speeds.iloc[:DAY, 2] = speeds.iloc[:DAY, 0].to_numpy()

    copies, shared = find(speeds)

    assert list(copies["sensor_id"]) == ["1002"]
    assert list(copies["source_sensor_id"]) == ["1001"]
    # Two sensors with the same first day: neither is a later copy.
    assert shared == 2


def test_sensors_stuck_at_the_same_speed_are_not_copies(
    make_speeds: MakeSpeeds,
) -> None:
    speeds = make_speeds("2017-01-02", 2 * DAY)
    speeds.iloc[:DAY, 0] = 65
    speeds.iloc[DAY:, 1] = 65

    copies, shared = find(speeds)

    assert (len(copies), shared) == (0, 0)


def test_flat_review_separates_night_and_day(make_speeds: MakeSpeeds) -> None:
    speeds = make_speeds("2017-01-02", 2 * DAY)
    speeds.iloc[12:36, 0] = 65  # 01:00 to 03:00
    speeds.iloc[120:160, 1] = 65  # 10:00 to 13:20
    hours = pd.DatetimeIndex(speeds.index).hour.to_numpy()
    weights = np.array([[1, 0.5, 0], [0, 1, 0], [0, 0, 1]])

    review = review_flat_readings(speeds.to_numpy(), hours, weights, Rules())

    limits = {limit["limit_hours"]: limit for limit in review["limits"]}
    assert list(limits) == [1, 2, 3, 6]
    assert [limit["readings_removed"] for limit in limits.values()] == [28, 16, 4, 0]
    assert limits[1]["steady_night_readings_kept"] == 12
    assert limits[1]["neighbours_changing_percent"] == 100
    runs = review["runs_over_limit"]
    assert runs["within one night"]["runs"] == 1
    assert runs["within one day"]["runs"] == 1
    assert runs["day and night"] == {"runs": 0}
    assert review["kept_before_a_flat_day"] == 0
