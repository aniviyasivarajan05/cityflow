import json

import numpy as np
import pandas as pd
import pytest

from forecasting.config import HORIZONS, HORIZONS_MINUTES
from forecasting.errors import ForecastingError
from forecasting.features import FEATURE_NAMES, FeatureMatrix
from forecasting.models import MODELS, Model
from forecasting.registry import Forecaster
from forecasting.stages import STAGES, Workflow


@pytest.fixture(scope="module")
def workflow(panel, settings, tmp_path_factory) -> Workflow:
    """A complete run on synthetic data."""
    root = tmp_path_factory.mktemp("forecasting")
    workflow = Workflow(settings, root, lambda: panel)
    for stage in STAGES:
        getattr(workflow, stage)()
    return workflow


@pytest.fixture
def forecaster(workflow) -> Forecaster:
    return Forecaster(workflow.paths.package)


@pytest.fixture
def history(panel) -> pd.DataFrame:
    end = 80 * 288
    rows = slice(end - 9 * 288, end)
    return pd.DataFrame(
        panel.speed[rows], index=panel.index[rows], columns=panel.network.sensor_ids
    )


def test_every_model_is_scored_on_the_same_windows(workflow):
    metrics = workflow.read_state("test")["metrics"]

    assert len(metrics) == 7
    for minutes in map(str, HORIZONS_MINUTES):
        for segment in ("all", "congested", "weekday_peak"):
            assert len({rows[minutes][segment]["windows"] for rows in metrics.values()}) == 1


def test_selection_uses_validation_results(workflow):
    choice = workflow.read_state("validate")

    assert choice["selected"] == min(choice["average_mae"], key=choice["average_mae"].get)
    assert choice["selected"] in MODELS


def test_selected_model_beats_the_baseline_on_learnable_data(workflow):
    comparison = workflow.read_state("test")["comparison"]
    assert all(row["all"]["improvement"] > 10 for row in comparison.values())


def test_shuffled_targets_remove_skill(workflow):
    result = workflow.read_state("audit-shuffled_target")

    for row in result["horizons"].values():
        assert row["skill"] > 0.1
        assert row["skill_shuffled"] < 0.02


def test_test_period_is_evaluated_once(workflow, panel):
    entries = json.loads(workflow.paths.test_log.read_text())
    workflow.test()
    assert json.loads(workflow.paths.test_log.read_text()) == entries
    assert len(entries) == 1

    changed = Workflow(
        type(workflow.settings)(**{**workflow.settings.to_dict(), "seed": 1}),
        workflow.paths.root,
        lambda: panel,
    )
    changed.get_state_path("validate").parent.mkdir(parents=True)
    changed.get_state_path("validate").write_text('{"selected": "ridge"}')
    with pytest.raises(ForecastingError, match="already evaluated"):
        changed.test()


def test_finished_work_is_not_repeated(workflow, monkeypatch):
    def fail(*_, **__):
        raise AssertionError("repeated")

    for name in ("fit", "calibrate", "evaluate"):
        monkeypatch.setattr(Workflow, name, fail)
    monkeypatch.setattr("forecasting.stages.Tuner", fail)
    for stage in ("prepare", "tune", "train", "validate", "test", "explain"):
        getattr(workflow, stage)()


def test_interrupted_training_continues(workflow, monkeypatch):
    trained = []
    original = Workflow.fit

    def record(self, name, horizon, matrix):
        trained.append((name, horizon))
        return original(self, name, horizon, matrix)

    monkeypatch.setattr(Workflow, "fit", record)
    workflow.get_state_path("training/lightgbm_30").unlink()
    path = workflow.get_model_path("lightgbm", 6)
    before = path.read_bytes()
    workflow.train()

    assert trained == [("lightgbm", 6)]
    # The same data and seed give the same model.
    assert path.read_bytes() == before


@pytest.mark.parametrize("name", MODELS)
def test_stored_models_predict_the_same(workflow, name, tmp_path):
    windows = workflow.list_period("validation")[slice(0, 500)]
    matrix = FeatureMatrix(workflow.builder, windows, 500)
    model = workflow.load_model(name, HORIZONS[0])
    path = tmp_path / workflow.get_model_path(name, HORIZONS[0]).name
    model.save(path)
    inputs = matrix.set_horizon(HORIZONS[0])

    np.testing.assert_array_equal(
        model.predict(inputs.copy()), Model.load(name, path).predict(inputs.copy())
    )


def test_shap_values_add_up_to_the_forecast(workflow):
    explained = workflow.read_state("explain")

    for group in ("all", "congested"):
        assert len(explained[group]["ranking"]) == len(FEATURE_NAMES)
        assert all(row["gap"] < 0.01 for row in explained[group]["horizons"].values())


def test_package_describes_the_model(workflow, forecaster):
    details = forecaster.details

    assert details["data_version"] == "synthetic"
    assert details["features"] == list(FEATURE_NAMES)
    assert details["metrics"]["test"]
    assert "Not validated for Thrissur" in details["scope"]
    assert workflow.read_state("package")["difference"] <= 1e-4


def test_forecaster_returns_forecasts_and_intervals(forecaster, history):
    forecast = forecaster.forecast(history)

    assert len(forecast) == 4 * len(HORIZONS)
    assert (forecast["lower_kmh"] <= forecast["speed_kmh"]).all()
    assert (forecast["speed_kmh"] <= forecast["upper_kmh"]).all()
    ahead = forecast["target_time"] - forecast["forecast_time"]
    assert (ahead == pd.to_timedelta(forecast["horizon_minutes"], unit="min")).all()
    assert (forecast["forecast_time"] == history.index[-1]).all()


def test_forecaster_leaves_out_sensors_without_recent_readings(forecaster, history):
    history.iloc[-12:, 0] = 0
    forecast = forecaster.forecast(history)
    assert set(forecast["sensor_id"]) == {"1002", "1003", "1004"}

    history.iloc[-12:] = np.nan
    with pytest.raises(ValueError, match="No sensor"):
        forecaster.forecast(history)


def test_forecaster_rejects_unsuitable_input(forecaster, history):
    with pytest.raises(ValueError, match="time zone"):
        forecaster.forecast(history.tz_localize(None))
    with pytest.raises(ValueError, match="every 5 minutes"):
        forecaster.forecast(history.drop(history.index[5]))
    with pytest.raises(ValueError, match="Unknown sensors: 9"):
        forecaster.forecast(history.rename(columns={"1001": "9"}))


def test_damaged_package_is_rejected(workflow, tmp_path):
    for file in workflow.paths.package.iterdir():
        (tmp_path / file.name).write_bytes(file.read_bytes())
    (tmp_path / "statistics.npz").write_bytes(b"damaged")

    with pytest.raises(ForecastingError, match="checksum"):
        Forecaster(tmp_path)
    with pytest.raises(ForecastingError, match="no saved model"):
        Forecaster(tmp_path / "missing")


def test_report_is_complete(workflow):
    text = (workflow.paths.report / "evaluation.md").read_text(encoding="utf-8")

    for name in ("mae", "mae-congested", "coverage", "hours", "bias", "shap"):
        assert f"({name}.png)" in text
        assert (workflow.paths.report / f"{name}.png").stat().st_size > 1000
    assert "Thrissur" in text and "nan" not in text


def test_runs_are_tracked(workflow):
    client = workflow.tracker.client
    runs = client.search_runs([workflow.tracker.experiment_id])

    assert {run.info.run_name for run in runs} == {
        "last_value", "last_week", "weekday_average", *MODELS, "package",
    }
    for run in runs:
        assert run.data.tags["data_version"] == "synthetic"
    assert "test_mae_all_60_min" in next(
        run.data.metrics for run in runs if run.info.run_name == "lightgbm"
    )
