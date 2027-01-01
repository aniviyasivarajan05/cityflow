from dataclasses import replace

import numpy as np
import pytest

from deep_learning.config import KINDS
from deep_learning.stages import BASE_MODELS, DeepWorkflow
from forecasting.config import HORIZONS, HORIZONS_MINUTES
from forecasting.errors import ForecastingError
from forecasting.state import read_json, write_json


def test_all_models_are_scored_on_the_same_targets(deep, workflow):
    for period in ("validation", "test"):
        result = deep.read_state("validate" if period == "validation" else period)
        windows = len(workflow.list_period(period))
        assert result["windows"] == windows
        for minutes in map(str, HORIZONS_MINUTES):
            for segment in ("all", "congested", "weekday_peak"):
                rows = [
                    *(result["base"][name][minutes][segment] for name in BASE_MODELS),
                    *(result["models"][kind][minutes][segment] for kind in KINDS),
                ]
                assert len({row["windows"] for row in rows}) == 1
            assert result["base"]["xgboost"][minutes]["all"]["windows"] == windows


def test_figures_of_the_existing_models_are_reproduced(deep, workflow):
    stored = workflow.read_state("test")
    for name, rows in deep.read_state("test")["base"].items():
        for minutes, segments in rows.items():
            for segment in ("all", "congested"):
                expected = stored["metrics"][name][minutes][segment]
                assert segments[segment]["mae"] == pytest.approx(expected["mae"])
    selected = workflow.read_state("validate")["selected"]
    coverage = deep.read_state("test")["base"][selected]["60"]["all"]["coverage"]
    assert coverage == pytest.approx(stored["intervals"]["60"]["all"]["coverage"])


def test_training_ends_before_the_validation_period(deep, panel):
    last = deep.sample_training(10**9).rows.max() + max(HORIZONS)
    assert last < panel.periods["validation"][0]
    assert deep.check_windows.rows.min() >= panel.periods["validation"][0]
    assert deep.check_windows.rows.max() + max(HORIZONS) < panel.periods["test"][0]


def test_intervals_are_calibrated_on_validation_data_only(deep):
    validation, test = deep.read_state("validate"), deep.read_state("test")
    assert test["margins"] == {}
    for kind in KINDS:
        assert validation["models"][kind]["60"]["all"]["coverage"] == pytest.approx(0.8, abs=0.02)


def test_saved_networks_repeat_the_stored_forecasts(deep):
    result = deep.read_state("check-saved")
    assert result["forecasts"] > 0 and result["difference"] < 1e-3


def test_the_decision_uses_validation_results(deep):
    validation = deep.read_state("validate")
    better = [
        kind for kind in KINDS
        if validation["comparison"][kind]["all"]["average"]["verdict"] == "better"
    ]
    assert validation["selected"] in (better or ["xgboost"])
    assert deep.read_state("audit")["passed"]


def test_a_finished_run_is_not_repeated(deep):
    modified = deep.get_state_path("test").stat().st_mtime_ns
    deep.train()
    deep.validate()
    deep.test()
    assert deep.get_state_path("test").stat().st_mtime_ns == modified
    assert len(read_json(deep.paths.test_log)) == 1


def test_another_run_may_not_use_the_test_period(deep, workflow, deep_settings):
    other = DeepWorkflow(workflow, replace(deep_settings, patience=9), deep.paths.root)
    write_json(other.get_state_path("validate"), {"selected": "xgboost", "margins": {}})
    with pytest.raises(ForecastingError, match="already evaluated"):
        other.test()


def test_forecasts_are_finite_and_ordered(deep, workflow):
    forecast = deep.read_prediction("test", "gru", 1)
    assert len(forecast) == len(workflow.list_period("test"))
    assert np.isfinite(forecast).all() and (np.diff(forecast, axis=2) >= 0).all()
