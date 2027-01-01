from dataclasses import replace

import numpy as np
import pytest
import torch

from deep_learning import training as module
from deep_learning.config import KINDS, Choice
from deep_learning.training import TrainedNetwork, build_batches, get_rate_share, train
from forecasting.errors import ForecastingError
from forecasting.state import read_json

CHOICE = Choice(8, 1e-2)


@pytest.fixture(scope="module")
def scaling(sequences, few):
    return sequences.fit_scaling(few, 1_000)


@pytest.fixture
def run(sequences, few, scaling, deep_settings):
    def start(folder, kind="gru", settings=deep_settings, epochs=3, seed=5):
        return train(
            kind, CHOICE, seed, epochs, sequences, few, few[:200], scaling, settings, folder
        )

    return start


@pytest.mark.parametrize("kind", KINDS)
def test_training_lowers_the_error(run, tmp_path, kind):
    epochs = run(tmp_path, kind)["epochs"]
    assert epochs[-1]["loss"] < epochs[0]["loss"]


@pytest.mark.parametrize("kind", KINDS)
def test_a_loaded_network_forecasts_the_same(run, sequences, few, tmp_path, kind):
    run(tmp_path, kind)
    first, second = (TrainedNetwork.load(tmp_path) for _ in range(2))
    forecast = first.forecast(sequences, few, 250)

    np.testing.assert_array_equal(forecast, second.forecast(sequences, few, 250))
    actual = sequences.get_changes(few) + sequences.builder.get_latest(few)[:, None]
    error = np.abs(forecast[:200, :, 1] - actual[:200]).mean()
    stored = read_json(tmp_path / "model.json")["validation_mae"]
    assert error == pytest.approx(stored, abs=1e-4)


def test_an_interrupted_run_ends_with_the_same_weights(run, tmp_path, monkeypatch):
    run(tmp_path / "whole")
    saves = []
    original = module.save_file

    def interrupt(content, path):
        original(content, path)
        saves.append(path)
        if len(saves) == 2:
            raise KeyboardInterrupt

    monkeypatch.setattr(module, "save_file", interrupt)
    with pytest.raises(KeyboardInterrupt):
        run(tmp_path / "parts")
    monkeypatch.undo()
    assert not (tmp_path / "parts" / "model.json").exists()
    run(tmp_path / "parts")

    whole, parts = (
        torch.load(tmp_path / name / "model.pt", weights_only=True) for name in ("whole", "parts")
    )
    assert all(torch.equal(whole[name], parts[name]) for name in whole)


def test_seeds_change_the_result(run, tmp_path):
    first, second = (run(tmp_path / str(seed), seed=seed) for seed in (1, 2))
    assert first["validation_mae"] != second["validation_mae"]


def test_training_stops_early_and_keeps_the_best_epoch(run, tmp_path, monkeypatch, deep_settings):
    errors = iter([3.0, 2.0, 2.5, 2.6, 1.0])
    monkeypatch.setattr(module, "measure_error", lambda *_: next(errors))
    details = run(tmp_path, settings=replace(deep_settings, patience=2), epochs=5)

    assert (details["best_epoch"], len(details["epochs"])) == (2, 4)
    checkpoint = torch.load(tmp_path / "checkpoint.pt", weights_only=True)
    saved = torch.load(tmp_path / "model.pt", weights_only=True)
    assert all(torch.equal(saved[name], checkpoint["best"][name]) for name in saved)
    assert any(not torch.equal(saved[name], checkpoint["network"][name]) for name in saved)


def test_gradients_are_clipped(run, tmp_path, monkeypatch):
    limits = []
    original = torch.nn.utils.clip_grad_norm_

    def clip(parameters, limit, **options):
        limits.append(limit)
        return original(parameters, limit, **options)

    monkeypatch.setattr(torch.nn.utils, "clip_grad_norm_", clip)
    run(tmp_path, epochs=1)
    assert set(limits) == {1.0}


def test_damaged_or_missing_networks_are_refused(run, tmp_path):
    with pytest.raises(ForecastingError, match="no saved network"):
        TrainedNetwork.load(tmp_path)
    run(tmp_path, epochs=1)
    with (tmp_path / "model.pt").open("ab") as file:
        file.write(b"0")
    with pytest.raises(ForecastingError, match="checksum"):
        TrainedNetwork.load(tmp_path)


def test_batches_hold_every_window_once(sequences, few, scaling):
    order = np.random.default_rng(0).permutation(len(few))
    batches = list(build_batches(sequences, few, scaling, 250, order))

    assert [len(inputs) for inputs, _ in batches] == [250, 250, 100]
    expected = sequences.build(few[order], scaling)[0]
    np.testing.assert_array_equal(torch.cat([inputs for inputs, _ in batches]), expected)


def test_the_learning_rate_rises_briefly_and_then_falls():
    shares = [get_rate_share(step, 1_000) for step in range(1_000)]
    assert shares[0] == pytest.approx(0.01)
    assert np.argmax(shares) < 110 and shares[-1] == pytest.approx(0.01)
