import numpy as np

from data_pipeline.config import Rules
from data_pipeline.levels import CONGESTED_RATIO, LEVEL_KEYS, LEVEL_LIMITS, LEVELS, get_levels


def test_the_levels_are_ordered_and_keep_the_congestion_limit() -> None:
    assert LEVEL_KEYS == ("severe", "congested", "slow", "free")
    assert list(LEVEL_LIMITS) == sorted(LEVEL_LIMITS)
    assert LEVELS[0]["from_ratio"] == 0
    assert CONGESTED_RATIO == LEVELS[LEVEL_KEYS.index("slow")]["from_ratio"] == 0.7
    assert Rules().congestion_ratio == CONGESTED_RATIO
    # Limits without a basis in the data are named as assumptions.
    assert {level["key"] for level in LEVELS if level["basis"] == "assumed"} == {
        "severe",
        "congested",
        "free",
    }


def test_a_speed_at_a_limit_belongs_to_the_faster_level() -> None:
    speed = np.array([0, 49.9, 50, 69.9, 70, 84.9, 85, 120, np.nan])
    assert get_levels(speed, 100.0).tolist() == [0, 0, 1, 1, 2, 2, 3, 3, -1]


def test_a_sensor_without_free_flow_speed_has_no_level() -> None:
    speed = np.full((2, 2), 60.0)
    assert get_levels(speed, np.array([100, np.nan])).tolist() == [[1, -1], [1, -1]]
