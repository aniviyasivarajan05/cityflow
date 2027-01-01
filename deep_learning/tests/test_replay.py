"""The synthetic data is too small for a fair choice, so the tests choose a network themselves."""

import numpy as np
import pytest

from data_pipeline.storage.postgres import open_transaction
from deep_learning import replay as module
from deep_learning.replay import ChosenWorkflow, NetworkForecaster
from deep_learning.stages import DeepWorkflow
from forecasting import replay
from forecasting.errors import ForecastingError


def choose(deep, monkeypatch, name):
    original = DeepWorkflow.read_state

    def read_state(self, state):
        content = original(self, state)
        return content | {"selected": name} if state == "validate" else content

    monkeypatch.setattr(DeepWorkflow, "read_state", read_state)


def read(engine, query):
    with open_transaction(engine) as cursor:
        cursor.execute(query)
        return cursor.fetchall()


def test_the_current_model_stays_without_a_clear_advantage(deep, monkeypatch):
    choose(deep, monkeypatch, "xgboost")
    with pytest.raises(ForecastingError, match="stay as they are"):
        ChosenWorkflow(deep)


def test_the_chosen_network_is_replayed_next_to_the_trees(
    deep, workflow, panel, engine, monkeypatch
):
    choose(deep, monkeypatch, "tcn")
    replay.run(panel, workflow.paths, engine=engine)
    result = module.run(deep, engine)

    runs = read(
        engine,
        "SELECT model_version, details->>'model_type', details->>'factor_method' "
        "FROM traffic.forecast_runs ORDER BY loaded_at",
    )
    assert runs[-1] == ("2.0.0", "Temporal convolution", "exchange") and len(runs) == 2
    for row in result["accuracy"]:
        assert row["mae"] == pytest.approx(row["reported_mae"], rel=0.1)
    assert read(engine, "SELECT count(*) FROM traffic.forecast_model_comparisons") == [(2,)]
    assert read(engine, "SELECT count(*) FROM traffic.forecast_level_results") == [(1,)]
    repeated = module.run(deep, engine)
    assert all(repeated[name]["changed"] == 0 for name in ("speed_forecasts", "observed_speeds"))


def test_the_saved_network_forecasts_from_plain_history(deep, monkeypatch):
    choose(deep, monkeypatch, "gru")
    chosen = ChosenWorkflow(deep)
    chosen.package()
    assert chosen.read_state("package")["difference"] <= 1e-3

    runs = deep.read_state("validate")["runs"]
    errors = {
        seed: np.mean([row["all"]["mae"] for row in runs[f"gru-{seed}"].values()])
        for seed in deep.settings.seeds
    }
    assert chosen.seed == min(errors, key=errors.get)
    with (chosen.package_folder / "statistics.npz").open("ab") as file:
        file.write(b"0")
    with pytest.raises(ForecastingError, match="checksum"):
        NetworkForecaster(chosen.package_folder)


def test_exchanged_inputs_rank_the_factors(deep, monkeypatch):
    choose(deep, monkeypatch, "gru")
    chosen = ChosenWorkflow(deep)
    chosen.explain()
    result = chosen.read_state("explain")
    importances = [row["importance"] for row in result["all"]["ranking"]]

    assert result["method"] == "exchange"
    assert {row["feature"] for row in result["all"]["ranking"]} == set(module.FACTORS)
    assert importances == sorted(importances, reverse=True) and importances[0] > 0
