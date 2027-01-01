"""Writes the comparison of all models as files and stores it next to the forecasts."""

import json
import logging
from typing import Any

from sqlalchemy import Engine

from data_pipeline import dataset
from data_pipeline.levels import LEVELS
from data_pipeline.storage.postgres import open_transaction
from deep_learning.comparison import REFERENCE
from deep_learning.config import DEEP_VERSION, KINDS
from deep_learning.sequences import CHANNELS
from deep_learning.stages import BASE_MODELS, DeepWorkflow
from forecasting.baselines import BASELINES
from forecasting.config import HORIZONS_MINUTES, MODEL_NAME
from forecasting.errors import ForecastingError
from forecasting.reporting import LABELS, build_table
from forecasting.state import read_json, write_json

logger = logging.getLogger(__name__)

MINUTES = tuple(map(str, HORIZONS_MINUTES))
VERDICTS = {"better": "better", "worse": "worse", "not_clear": "not clear"}
DIGITS = 6

SAVE = """
INSERT INTO traffic.forecast_model_comparisons AS t (run_id, version, results)
SELECT r.id, %(comparison_version)s, %(results)s
FROM traffic.forecast_runs r JOIN traffic.data_sources d ON d.id = r.data_source_id
WHERE d.slug = %(slug)s AND r.model_name = %(name)s AND r.data_version = %(data_version)s
ON CONFLICT (run_id) DO UPDATE SET
    version = excluded.version, results = excluded.results, loaded_at = now()
WHERE (t.version, t.results) IS DISTINCT FROM (excluded.version, excluded.results)
"""
FIND = """
SELECT count(*) FROM traffic.forecast_model_comparisons c
JOIN traffic.forecast_runs r ON r.id = c.run_id WHERE r.data_version = %(data_version)s
"""


def shorten(value: Any) -> Any:
    """Round all figures, which keeps the stored results readable."""
    if isinstance(value, dict):
        return {name: shorten(entry) for name, entry in value.items()}
    if isinstance(value, list):
        return [shorten(entry) for entry in value]
    return round(value, DIGITS) if isinstance(value, float) else value


def average(rows: dict[str, Any]) -> float:
    return sum(rows[minutes]["all"]["mae"] for minutes in MINUTES) / len(MINUTES)


def build(workflow: DeepWorkflow) -> dict[str, Any]:
    validation, test, measured = (
        workflow.read_state(name) for name in ("validate", "test", "measure")
    )

    def describe(name: str) -> dict[str, Any]:
        network = name in KINDS
        group = "models" if network else "base"
        spread = None
        if network:
            runs = [
                average(rows)
                for key, rows in validation["runs"].items()
                if key.rsplit("-", 1)[0] == name
            ]
            mean = sum(runs) / len(runs)
            spread = (sum((run - mean) ** 2 for run in runs) / max(len(runs) - 1, 1)) ** 0.5
        return {
            "name": name,
            "label": LABELS[name],
            "family": "neural_network"
            if network
            else "baseline" if name in BASELINES else "machine_learning",
            "training_runs": len(workflow.settings.seeds) if network else 1,
            "validation_mae": average(validation[group][name]),
            "validation_mae_spread": spread,
            "horizons": test[group][name],
            "size": measured["models"].get(name),
        }

    return shorten(
        {
            "data_version": workflow.base.panel.version,
            "run_id": workflow.paths.run_id,
            "version": DEEP_VERSION,
            "reference": REFERENCE,
            "chosen": validation["selected"],
            "windows": {"validation": validation["windows"], "test": test["windows"]},
            "training_windows": workflow.settings.training_windows,
            "channels": list(CHANNELS),
            "levels": list(LEVELS),
            "measured_sensors": measured["sensors"],
            "models": [describe(name) for name in (*BASE_MODELS, *KINDS)],
            "comparison": {
                kind: {
                    "validation": validation["comparison"][kind],
                    "test": test["comparison"][kind],
                    "levels": test["level_differences"][kind],
                }
                for kind in KINDS
            },
        }
    )


def show(row: dict[str, Any], name: str, digits: int = 2, factor: float = 1) -> str:
    value = row.get(name)
    if value is None:
        return ""
    text = f"{factor * value:.{digits}f}"
    spread = row.get(f"{name}_spread")
    return text if spread is None else f"{text} ± {factor * spread:.{digits}f}"


def build_report(results: dict[str, Any], tuning: dict[str, Any], runs: dict[str, Any]) -> str:
    """The figures as text. Networks show the average of their runs ± standard deviation."""
    models = results["models"]
    header = ["Model", *(f"{minutes} min" for minutes in MINUTES)]

    def list_rows(segment: str, name: str, **options: Any) -> list[list[str]]:
        return [
            [model["label"], *(show(model["horizons"][m][segment], name, **options) for m in MINUTES)]
            for model in models
            if name in model["horizons"]["15"][segment]
        ]

    parts = ["# Neural networks for speed forecasts"]
    for segment, title in (("all", "all windows"), ("congested", "congested periods")):
        for name, label in (("mae", "Mean absolute error"), ("rmse", "Root mean squared error")):
            parts += [f"## {label}, {title} (km/h)", build_table(header, list_rows(segment, name))]
        parts += [
            f"## Speeds inside the 80% interval, {title} (%)",
            build_table(header, list_rows(segment, "coverage", digits=1, factor=100)),
            f"## Mean width of the interval, {title} (km/h)",
            build_table(header, list_rows(segment, "width")),
        ]
    for key in ("severe", "congested", "slow", "free", "average"):
        rows = list_rows("levels", key, digits=1, factor=100)
        parts += [f"## Share found, {key} (%)", build_table(header, rows)]
    for period in ("validation", "test"):
        for segment in ("all", "congested"):
            rows = [
                [LABELS[kind], *(
                    f"{row['improvement']:.1f} ({row['interval'][0]:.1f} to "
                    f"{row['interval'][1]:.1f}), {VERDICTS[row['verdict']]}"
                    for row in (values[period][segment][key] for key in ("average", *MINUTES))
                )]
                for kind, values in results["comparison"].items()
            ]
            parts += [
                f"## Error lower than XGBoost by %, {period}, {segment}",
                build_table(["Model", "Average", *header[1:]], rows),
            ]
    parts += [
        "## Difference of the average share found from XGBoost (points)",
        build_table(header, [
            [LABELS[kind], *(
                " to ".join(f"{100 * limit:.1f}" for limit in values["levels"][m]) for m in MINUTES
            )]
            for kind, values in results["comparison"].items()
        ]),
        "## Size and speed",
        build_table(
            ["Model", "Parameters", "MB", "Training (min)", "Forecast of all sensors (ms)"],
            [
                [
                    model["label"],
                    model["size"]["parameters"] or "",
                    f"{model['size']['bytes'] / 1e6:.2f}",
                    f"{model['size']['training_seconds'] / 60:.1f}",
                    model["size"]["forecast_milliseconds"],
                ]
                for model in models
                if model["size"]
            ],
        ),
        "## Validation error (km/h)",
        build_table(
            ["Model", "Average of the horizons"],
            [[model["label"], show(model, "validation_mae", 3)] for model in models],
        ),
        "## Tuning",
        build_table(
            ["Model", "Width", "Learning rate", "Validation error", "Seconds"],
            [
                [LABELS[kind], row["width"], row["learning_rate"],
                 f"{row['validation_mae']:.3f}", row["seconds"]]
                for kind, values in tuning.items()
                for row in values["choices"]
            ],
        ),
        "## Training runs",
        build_table(
            ["Run", "Best epoch", "Epochs", "Validation sample", "Minutes"],
            [
                [name, row["best_epoch"], len(row["epochs"]), f"{row['validation_mae']:.3f}",
                 f"{row['seconds'] / 60:.1f}"]
                for name, row in runs.items()
            ],
        ),
    ]
    return "\n\n".join(parts) + "\n"


def write(workflow: DeepWorkflow) -> dict[str, Any]:
    results = build(workflow)
    tuning = {kind: workflow.read_state(f"tuning-{kind}") for kind in KINDS}
    runs = {
        f"{kind}-{seed}": read_json(workflow.get_folder(kind, seed) / "model.json")
        for kind, seed in workflow.list_runs()
    }
    folder = workflow.paths.report
    write_json(folder / "comparison.json", results)
    (folder / "comparison.md").write_text(build_report(results, tuning, runs), encoding="utf-8")
    for model in results["models"]:
        if model["family"] == "neural_network":
            workflow.base.tracker.record(
                model["name"],
                parameters={
                    **tuning[model["name"]]["selected"],
                    "training_windows": results["training_windows"],
                    "seeds": list(workflow.settings.seeds),
                },
                metrics={
                    f"test_{metric}_{segment}_{minutes}_min": model["horizons"][minutes][segment][
                        metric
                    ]
                    for minutes in MINUTES
                    for segment in ("all", "congested")
                    for metric in ("mae", "rmse", "coverage")
                },
            )
    logger.info("Report written to %s", folder)
    return results


def store(workflow: DeepWorkflow, engine: Engine | None = None) -> int:
    """Save the comparison next to every stored run of the same data.

    Returns the number of changed rows, which is 0 if repeated.
    """
    results = build(workflow)
    values = {
        "results": json.dumps(results),
        "comparison_version": results["run_id"],
        "slug": dataset.SLUG,
        "name": MODEL_NAME,
        "data_version": results["data_version"],
    }
    with open_transaction(engine) as cursor:
        cursor.execute(SAVE, values)
        changed = cursor.rowcount
        cursor.execute(FIND, values)
        if not cursor.fetchone()[0]:
            raise ForecastingError(
                "The forecasts are not in the database. Run the replay of the forecasting "
                "package first"
            )
    logger.info("Database: %d rows changed", changed)
    return changed
