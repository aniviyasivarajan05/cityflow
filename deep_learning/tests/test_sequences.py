import numpy as np

from deep_learning.sequences import (
    CHANNELS,
    PAST,
    SCALED_CHANNELS,
    SPEED_CHANNELS,
    STEPS,
    TARGET_STEPS,
    SequenceBuilder,
    smooth,
)
from forecasting.audit import scramble
from forecasting.config import HORIZONS
from forecasting.datasets import Windows
from forecasting.features import FeatureBuilder, build_statistics


def get(raw, name):
    return raw[:, :, CHANNELS.index(name)]


def test_a_sequence_covers_the_last_hour_and_the_next_two(sequences, few):
    raw, latest = sequences.build_raw(few)

    assert raw.shape == (len(few), 36, len(CHANNELS))
    assert STEPS[0] == -11 and STEPS[-1] == 24
    assert [STEPS[step] for step in TARGET_STEPS] == list(HORIZONS)
    speed = sequences.builder.panel.speed
    for step in (-11, 0):
        expected = speed[few.rows + step, few.columns] - latest
        np.testing.assert_allclose(get(raw, "reading")[:, step + 11], expected, atol=1e-4)


def test_steps_after_the_forecast_time_hold_no_reading(sequences, few):
    raw, _ = sequences.build_raw(few)

    assert np.isnan(get(raw, "reading")[:, ~PAST]).all()
    assert (get(raw, "reading_known")[:, ~PAST] == 0).all()


def test_inputs_do_not_change_when_the_future_changes(panel, sequences, training):
    for row in np.random.default_rng(3).choice(np.unique(training.rows), 3, replace=False):
        window = training[training.rows == row]
        later = np.arange(row + 1, len(panel.speed))
        changed = scramble(panel, later, 0)
        after = SequenceBuilder(FeatureBuilder(changed, build_statistics(changed)))
        np.testing.assert_array_equal(
            sequences.build_raw(window)[0], after.build_raw(window)[0]
        )
        present = scramble(panel, np.array([row]), 0)
        reacting = SequenceBuilder(FeatureBuilder(present, sequences.builder.statistics))
        assert (sequences.build_raw(window)[0] != reacting.build_raw(window)[0]).any()


def test_a_sensor_ignores_all_other_sensors(panel, sequences, few):
    chosen = few[few.columns == 1]
    speed = panel.speed.copy()
    speed[:, [0, 2, 3]] = 50
    other = SequenceBuilder(
        FeatureBuilder(panel.with_speed(speed), sequences.builder.statistics)
    )
    np.testing.assert_array_equal(
        sequences.build_raw(chosen)[0], other.build_raw(chosen)[0]
    )


def test_missing_readings_are_marked_and_become_zero(panel, sequences, few):
    speed = panel.speed.copy()
    window = few[:1]
    speed[window.rows[0] - 2, window.columns[0]] = np.nan
    builder = SequenceBuilder(
        FeatureBuilder(panel.with_speed(speed), sequences.builder.statistics)
    )
    inputs, _ = builder.build(window, sequences.fit_scaling(few, 100))

    assert np.isfinite(inputs).all()
    assert get(inputs, "reading")[0, 9] == 0
    assert get(inputs, "reading_known")[0, 9] == 0
    assert get(inputs, "reading_known")[0, 11] == 1


def test_scaling_uses_the_given_training_windows_only(panel, sequences, few):
    scaling = sequences.fit_scaling(few, 100)
    later = np.arange(panel.periods["train"][1], len(panel.speed))
    changed = scramble(panel, later, 0)
    after = SequenceBuilder(FeatureBuilder(changed, build_statistics(changed)))

    assert after.fit_scaling(few, 250).to_dict() == scaling.to_dict()
    values = sequences.build(few, scaling)[0][:, :, : len(SCALED_CHANNELS)]
    known = get(sequences.build_raw(few)[0], "latest_speed")
    np.testing.assert_allclose(scaling.mean[len(SPEED_CHANNELS)], known.mean(), rtol=1e-4)
    constant = values[:, 0, len(SPEED_CHANNELS)]
    np.testing.assert_allclose([constant.mean(), constant.std()], [0, 1], atol=1e-3)
    np.testing.assert_allclose(
        scaling.change, np.abs(sequences.get_changes(few)).mean(axis=0), rtol=1e-4
    )


def test_smoothing_leaves_out_missing_readings():
    speed = np.array([[10.0], [20.0], [np.nan], [40.0], [np.nan], [np.nan], [np.nan], [np.nan]])
    result = smooth(speed)[:, 0]
    np.testing.assert_allclose(result[:6], [15, 70 / 3, 70 / 3, 30, 40, 40], rtol=1e-6)
    assert np.isnan(result[6:]).all()


def test_the_first_days_have_no_earlier_speeds(sequences):
    raw, _ = sequences.build_raw(Windows(np.array([100]), np.array([0])))
    assert (get(raw, "yesterday_known") == 0).all()
    assert (get(raw, "last_week_known") == 0).all()
