"""Decides which readings and windows may be used to train and score forecasts."""

import numpy as np

from data_pipeline.config import Rules


def count_ahead(mask: np.ndarray, length: int) -> np.ndarray:
    """Count the marked rows among `length` rows starting at each possible row."""
    totals = np.zeros((len(mask) + 1, mask.shape[1]), dtype=np.int32)
    np.cumsum(mask, axis=0, out=totals[1:])
    return totals[length:] - totals[:-length]


def find_usable_targets(observed: np.ndarray, duplicated: np.ndarray) -> np.ndarray:
    """Only readings that were observed and are not copies may be predicted or scored."""
    return observed & ~duplicated


def find_usable_windows(
    targets: np.ndarray,
    duplicated: np.ndarray,
    periods: list[tuple[int, int]],
    rules: Rules,
) -> np.ndarray:
    """Mark the last input reading of each window that may be used.

    A window has `input_readings` inputs followed by `horizon_readings` targets of one
    sensor. No input may be a copy, every target must be usable, and the whole window
    must lie in one period, so that periods share no readings.
    """
    usable = np.zeros(targets.shape, dtype=bool)
    inputs, horizon = rules.input_readings, rules.horizon_readings
    for start, end in periods:
        windows = end - start - inputs - horizon + 1
        if windows <= 0:
            continue
        copied_inputs = count_ahead(duplicated[start : end - horizon], inputs)
        unusable_targets = count_ahead(~targets[start + inputs : end], horizon)
        first = start + inputs - 1
        usable[first : first + windows] = (copied_inputs == 0) & (unusable_targets == 0)
    return usable
