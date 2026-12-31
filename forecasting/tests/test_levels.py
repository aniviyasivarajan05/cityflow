import json

import numpy as np
import pytest

from data_pipeline.levels import LEVEL_KEYS
from data_pipeline.storage.postgres import open_transaction
from forecasting import levels
from forecasting.config import HORIZONS_MINUTES, MODEL_NAME, MODEL_VERSION
from forecasting.errors import ForecastingError
from forecasting.stages import STAGES


def test_windows_are_counted_by_day_and_level():
    actual, forecast = np.array([0, 0, 3, 3]), np.array([0, 1, 3, 2])
    counts = levels.count_levels(actual, forecast, np.array([0, 1, 1, 1]), 2)
    assert counts.shape == (2, 4, 4)
    assert counts[0].sum() == 1 and counts[0, 0, 0] == 1
    assert (counts[1, 0, 1], counts[1, 3, 3], counts[1, 3, 2]) == (1, 1, 1)


def test_scores_come_from_the_matrix():
    matrix = np.array([[6, 2, 1, 1], [1, 7, 2, 0], [0, 1, 8, 1], [0, 0, 5, 65]])
    scores = levels.describe(matrix)
    assert scores["recall"]["severe"] == 0.6 and scores["recall"]["congested"] == 0.7
    assert scores["precision"]["slow"] == 0.5
    assert scores["accuracy"] == 0.86
    assert scores["average_recall"] == pytest.approx((0.6 + 0.7 + 0.8 + 65 / 70) / 4, abs=1e-6)
    # Below the limit of 70%: 20 observed, 17 forecast and 16 both
    assert scores["congestion_recall"] == 0.8
    assert scores["congestion_precision"] == round(16 / 17, 6)


def test_levels_that_never_occur_have_no_recall():
    matrix = np.diag([0, 3, 4, 5])
    scores = levels.describe(matrix)
    assert scores["recall"]["severe"] is None and scores["average_recall"] == 1


def test_every_horizon_is_compared_with_a_baseline(workflow):
    results = levels.evaluate(workflow)
    assert list(results["horizons"]) == [str(minutes) for minutes in HORIZONS_MINUTES]
    for row in results["horizons"].values():
        assert np.sum(row["model"]["matrix"]) == np.sum(row["baseline"]["matrix"])
        # Both are judged on the same observed levels.
        for observed in range(4):
            assert sum(row["model"]["matrix"][observed]) == sum(
                row["baseline"]["matrix"][observed]
            )
        low, high = row["average_recall_difference"]
        assert low <= high
    assert "| Model |" in levels.build_report(results)
    assert set(row["observed"]) == set(LEVEL_KEYS)


def test_nothing_is_trained_or_changed(workflow, monkeypatch):
    def refuse(*arguments, **options):
        raise AssertionError("A model was trained")

    files = {
        path: path.read_bytes() for path in workflow.paths.root.rglob("*") if path.is_file()
    }
    monkeypatch.setattr(levels, "store", lambda results, engine: 0)
    for stage in STAGES:
        monkeypatch.setattr(workflow, stage, refuse, raising=False)
    levels.run(workflow)
    written = workflow.paths.report / "levels.json"
    assert json.loads(written.read_text())["horizons"]
    assert all(path.read_bytes() == content for path, content in files.items())


def test_the_results_are_stored_once_for_the_replayed_run(workflow, engine):
    with pytest.raises(ForecastingError, match="Run replay first"):
        levels.store(levels.evaluate(workflow), engine)
    results = levels.evaluate(workflow)
    with open_transaction(engine) as cursor:
        cursor.execute(
            "INSERT INTO traffic.forecast_runs (data_source_id, model_name, model_version, "
            "data_version, issue_interval_minutes, default_issued_at, details) "
            "SELECT id, %s, %s, %s, 30, now(), '{}' FROM traffic.data_sources",
            (MODEL_NAME, MODEL_VERSION, results["data_version"]),
        )
    assert levels.store(results, engine) == 1
    assert levels.store(results, engine) == 0
