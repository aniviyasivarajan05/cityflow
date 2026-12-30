import numpy as np
import pytest

from data_pipeline.config import Rules, read_rules
from data_pipeline.errors import PipelineError
from data_pipeline.usability import find_usable_targets, find_usable_windows

RULES = Rules(input_readings=3, horizon_readings=2)


def get_usable_rows(
    rows: int, copied: slice, observed: np.ndarray, periods: list[tuple[int, int]]
) -> list[int]:
    duplicated = np.zeros((rows, 1), dtype=bool)
    duplicated[copied] = True
    targets = find_usable_targets(observed[:, None], duplicated)
    windows = find_usable_windows(targets, duplicated, periods, RULES)
    return np.flatnonzero(windows[:, 0]).tolist()


def test_windows_never_touch_copied_readings() -> None:
    rows = get_usable_rows(20, slice(8, 11), np.ones(20, dtype=bool), [(0, 20)])

    # Row 5 predicts rows 6 and 7. Row 13 uses rows 11 to 13.
    assert rows == [2, 3, 4, 5, 13, 14, 15, 16, 17]


def test_windows_stay_within_one_period() -> None:
    rows = get_usable_rows(
        20, slice(0, 0), np.ones(20, dtype=bool), [(0, 8), (8, 11), (11, 20)]
    )

    assert rows == [2, 3, 4, 5, 13, 14, 15, 16, 17]


def test_targets_must_be_observed_but_inputs_may_be_missing() -> None:
    observed = np.ones(12, dtype=bool)
    observed[6] = False

    rows = get_usable_rows(12, slice(0, 0), observed, [(0, 12)])

    assert rows == [2, 3, 6, 7, 8, 9]


def test_windows_agree_with_a_direct_check() -> None:
    rng = np.random.default_rng(3)
    duplicated = rng.random((300, 4)) < 0.05
    targets = find_usable_targets(rng.random((300, 4)) > 0.05, duplicated)
    periods = [(0, 210), (210, 240), (240, 300)]

    expected = np.zeros_like(targets)
    for start, end in periods:
        for last in range(start + 2, end - 2):
            expected[last] = ~duplicated[last - 2 : last + 1].any(axis=0) & targets[
                last + 1 : last + 3
            ].all(axis=0)

    np.testing.assert_array_equal(
        find_usable_windows(targets, duplicated, periods, RULES), expected
    )


def test_rules_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PIPELINE_FLAT_LIMIT_HOURS", "2")
    assert read_rules().flat_limit_readings == 24

    monkeypatch.setenv("PIPELINE_FLAT_LIMIT_HOURS", "0")
    with pytest.raises(PipelineError, match="PIPELINE_FLAT_LIMIT_HOURS"):
        read_rules()
