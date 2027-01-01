import json

import pytest

from data_pipeline.storage.postgres import open_transaction
from deep_learning import results
from deep_learning.config import KINDS
from forecasting import replay
from forecasting.errors import ForecastingError


def read(engine):
    with open_transaction(engine) as cursor:
        cursor.execute("SELECT results, loaded_at FROM traffic.forecast_model_comparisons")
        return cursor.fetchall()


def test_results_cover_every_model(deep):
    built = results.build(deep)
    models = {model["name"]: model for model in built["models"]}

    assert len(models) == 10
    for kind in KINDS:
        assert models[kind]["training_runs"] == 2
        assert models[kind]["horizons"]["15"]["all"]["mae_spread"] >= 0
        assert models[kind]["size"]["parameters"] > 0
        assert set(built["comparison"][kind]) == {"validation", "test", "levels"}
    assert models["last_value"]["size"] is None


def test_the_report_lists_every_model(deep):
    results.write(deep)
    text = (deep.paths.report / "comparison.md").read_text(encoding="utf-8")
    assert all(label in text for label in ("XGBoost", "GRU", "Transformer", "±"))
    content = json.loads((deep.paths.report / "comparison.json").read_text(encoding="utf-8"))
    assert content["run_id"] == deep.paths.run_id


def test_results_need_stored_forecasts(deep, engine):  # noqa: F811
    with pytest.raises(ForecastingError, match="not in the database"):
        results.store(deep, engine)


def test_loading_twice_stores_one_row_and_changes_nothing(deep, workflow, panel, engine):
    replay.run(panel, workflow.paths, engine=engine)

    assert results.store(deep, engine) == 1
    first = read(engine)
    assert results.store(deep, engine) == 0
    assert read(engine) == first and len(first) == 1
