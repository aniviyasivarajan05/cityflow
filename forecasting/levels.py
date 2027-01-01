"""Scores how well the stored test forecasts predict the congestion levels.

The forecasts of the evaluation are read from its files. Nothing is trained, selected or
forecast again, and the stored results of the models do not change.
"""

import json
import logging
from typing import Any

import numpy as np
from sqlalchemy import Engine

from data_pipeline import dataset
from data_pipeline.levels import CONGESTED, LEVEL_KEYS, LEVELS, get_levels
from data_pipeline.storage.postgres import open_transaction
from forecasting.baselines import BASELINES
from forecasting.config import HORIZONS, HORIZONS_MINUTES, MODEL_NAME, MODEL_VERSION
from forecasting.errors import ForecastingError
from forecasting.evaluation import CONFIDENCE
from forecasting.reporting import LABELS, build_table
from forecasting.stages import Workflow
from forecasting.state import write_json

logger = logging.getLogger(__name__)

COUNT = len(LEVEL_KEYS)
RESAMPLES = 2_000
SAVE = """
INSERT INTO traffic.forecast_level_results AS t (run_id, results)
SELECT r.id, %(results)s
FROM traffic.forecast_runs r JOIN traffic.data_sources d ON d.id = r.data_source_id
WHERE d.slug = %(slug)s AND r.model_name = %(name)s AND r.model_version = %(version)s
    AND r.data_version = %(data_version)s
ON CONFLICT (run_id) DO UPDATE SET results = excluded.results, loaded_at = now()
WHERE t.results IS DISTINCT FROM excluded.results
"""
FIND = """
SELECT count(*) FROM traffic.forecast_level_results l
JOIN traffic.forecast_runs r ON r.id = l.run_id WHERE r.data_version = %(data_version)s
"""


def count_levels(
    actual: np.ndarray, forecast: np.ndarray, days: np.ndarray, number: int
) -> np.ndarray:
    """Count the windows of each day by observed and forecast level."""
    codes = (days.astype(np.int64) * COUNT + actual) * COUNT + forecast
    return np.bincount(codes, minlength=number * COUNT**2).reshape(number, COUNT, COUNT)


def get_recall(matrix: np.ndarray) -> np.ndarray:
    """Share of the windows of each observed level that were forecast with it."""
    totals = matrix.sum(axis=-1)
    hits = np.diagonal(matrix, axis1=-2, axis2=-1)
    return np.divide(hits, totals, out=np.full(hits.shape, np.nan), where=totals > 0)


def describe(matrix: np.ndarray) -> dict[str, Any]:
    """Figures of one matrix of observed (row) and forecast (column) levels."""
    recall = get_recall(matrix)
    precision = get_recall(matrix.T)
    congested, total = slice(0, CONGESTED + 1), matrix.sum()
    observed, forecast = matrix[congested].sum(), matrix[:, congested].sum()
    both = matrix[congested, congested].sum()

    def name(values: np.ndarray) -> dict[str, float | None]:
        return {
            key: None if np.isnan(value) else round(float(value), 6)
            for key, value in zip(LEVEL_KEYS, values, strict=True)
        }

    return {
        "matrix": matrix.tolist(),
        "recall": name(recall),
        "precision": name(precision),
        "accuracy": round(float(np.trace(matrix) / total), 6),
        "average_recall": round(float(np.nanmean(recall)), 6),
        # Congested and severe together, below the 70% limit
        "congestion_recall": round(float(both / observed), 6) if observed else None,
        "congestion_precision": round(float(both / forecast), 6) if forecast else None,
    }


def compare(model: np.ndarray, baseline: np.ndarray) -> list[float]:
    """95% interval of the difference in average recall, from resampling whole days."""
    drawn = np.random.default_rng(0).integers(0, len(model), (RESAMPLES, len(model)))
    differences = [
        np.nanmean(get_recall(model[days].sum(axis=0)))
        - np.nanmean(get_recall(baseline[days].sum(axis=0)))
        for days in drawn
    ]
    margin = 50 * (1 - CONFIDENCE)
    return [round(float(v), 6) for v in np.percentile(differences, (margin, 100 - margin))]


def evaluate(workflow: Workflow) -> dict[str, Any]:
    choice = workflow.read_state("validate")
    workflow.read_state("test")
    selected = choice["selected"]

    def count(period: str, name: str, horizon: int) -> np.ndarray:
        windows = workflow.list_period(period)
        free_flow = workflow.free_flow[windows.columns]
        actual = workflow.builder.get_target(windows, horizon)
        forecast = workflow.read_prediction(period, name, horizon)
        if len(forecast) != len(actual):
            raise ForecastingError(f"{name} did not forecast every window")
        dates = workflow.panel.calendar.date[windows.rows + horizon]
        _, days = np.unique(dates, return_inverse=True)
        return count_levels(
            get_levels(actual, free_flow),
            get_levels(forecast, free_flow),
            days,
            int(days.max()) + 1,
        )

    horizons = {}
    for minutes, horizon in zip(HORIZONS_MINUTES, HORIZONS, strict=True):
        # The baseline is chosen like the model: on validation data.
        baseline = max(
            BASELINES,
            key=lambda name: np.nanmean(
                get_recall(count("validation", name, horizon).sum(axis=0))
            ),
        )
        model = count("test", selected, horizon)
        simple = count("test", baseline, horizon)
        horizons[str(minutes)] = {
            "windows": int(model.sum()),
            "observed": dict(
                zip(LEVEL_KEYS, model.sum(axis=(0, 2)).tolist(), strict=True)
            ),
            "model": describe(model.sum(axis=0)),
            "baseline": {
                "name": baseline,
                "label": LABELS[baseline],
                **describe(simple.sum(axis=0)),
            },
            "average_recall_difference": compare(model, simple),
        }
    return {
        "data_version": workflow.panel.version,
        "model": LABELS[selected],
        "levels": list(LEVELS),
        "horizons": horizons,
    }


def build_report(results: dict[str, Any]) -> str:
    """The figures as text. Rows of a matrix are observed levels, columns forecast ones."""

    def show(share: float | None) -> str:
        return "" if share is None else f"{100 * share:.1f}%"

    names = {level["key"]: level["label"] for level in results["levels"]}
    parts = [
        "# Forecasts of congestion levels",
        f"{results['model']} on the test period. The stored forecasts were used, and nothing "
        "was trained again.",
    ]
    for minutes, row in results["horizons"].items():
        parts.append(f"## {minutes} minutes")
        rows = []
        for title, part in (("Model", row["model"]), (row["baseline"]["label"], row["baseline"])):
            rows.append(
                [
                    title,
                    *(show(part["recall"][key]) for key in names),
                    show(part["average_recall"]),
                    show(part["congestion_recall"]),
                    show(part["congestion_precision"]),
                    show(part["accuracy"]),
                ]
            )
        header = [
            "Share found",
            *names.values(),
            "Average",
            "Below 70%",
            "Correct below 70%",
            "All correct",
        ]
        parts.append(build_table(header, rows))
        for title, part in (("Model", row["model"]), (row["baseline"]["label"], row["baseline"])):
            matrix = [
                [label, *(f"{value:,}" for value in line)]
                for label, line in zip(names.values(), part["matrix"], strict=True)
            ]
            header = [f"{title}: observed", *(f"Forecast {label}" for label in names.values())]
            parts.append(build_table(header, matrix))
    return "\n\n".join(parts) + "\n"


def store(
    results: dict[str, Any], engine: Engine | None = None, version: str = MODEL_VERSION
) -> int:
    """Save the figures next to the replayed forecasts. Returns the number of changed rows."""
    values = {
        "results": json.dumps(results),
        "slug": dataset.SLUG,
        "name": MODEL_NAME,
        "version": version,
        "data_version": results["data_version"],
    }
    with open_transaction(engine) as cursor:
        cursor.execute(SAVE, values)
        changed = cursor.rowcount
        cursor.execute(FIND, values)
        if not cursor.fetchone()[0]:
            raise ForecastingError("The forecasts are not in the database. Run replay first")
    return changed


def run(workflow: Workflow, engine: Engine | None = None) -> dict[str, Any]:
    results = evaluate(workflow)
    write_json(workflow.paths.report / "levels.json", results)
    (workflow.paths.report / "levels.md").write_text(build_report(results), encoding="utf-8")
    for minutes, row in results["horizons"].items():
        logger.info(
            "%s min: average recall %.3f, %s %.3f",
            minutes,
            row["model"]["average_recall"],
            row["baseline"]["name"],
            row["baseline"]["average_recall"],
        )
    logger.info("Database: %d rows changed", store(results, engine))
    return results
