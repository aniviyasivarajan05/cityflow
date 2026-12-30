"""Records parameters, metrics and files in a local MLflow database."""

import os
from pathlib import Path
from typing import Any

# Read when MLflow is imported. Nothing about a run may leave the computer.
os.environ["MLFLOW_DISABLE_TELEMETRY"] = "true"
os.environ["DO_NOT_TRACK"] = "true"
os.environ["MLFLOW_DISABLE_AGENT_HINT"] = "1"

from mlflow.tracking import MlflowClient  # noqa: E402

from forecasting.config import MODEL_NAME, ForecastPaths  # noqa: E402


class Tracker:
    """Keeps one MLflow run per model and pipeline run, also when stages are repeated."""

    def __init__(self, paths: ForecastPaths, tags: dict[str, str]) -> None:
        paths.root.mkdir(parents=True, exist_ok=True)
        self.client = MlflowClient(tracking_uri=f"sqlite:///{paths.tracking.as_posix()}")
        experiment = self.client.get_experiment_by_name(MODEL_NAME)
        self.experiment_id = (
            experiment.experiment_id
            if experiment
            else self.client.create_experiment(
                MODEL_NAME, artifact_location=paths.tracking_artifacts.as_uri()
            )
        )
        self.run_key = paths.run_id
        self.tags = tags

    def record(
        self,
        name: str,
        parameters: dict[str, Any] | None = None,
        metrics: dict[str, float] | None = None,
        files: list[Path] | None = None,
    ) -> None:
        found = self.client.search_runs(
            [self.experiment_id],
            f"tags.run_key = '{self.run_key}' and attributes.run_name = '{name}'",
        )
        if found:
            run_id = found[0].info.run_id
        else:
            tags = {**self.tags, "run_key": self.run_key}
            run_id = self.client.create_run(
                self.experiment_id, tags=tags, run_name=name
            ).info.run_id
        for key, value in (parameters or {}).items():
            self.client.log_param(run_id, key, value)
        for key, value in (metrics or {}).items():
            self.client.log_metric(run_id, key, value)
        for file in files or []:
            if file.is_dir():
                self.client.log_artifacts(run_id, str(file), file.name)
            else:
                self.client.log_artifact(run_id, str(file))
        self.client.set_terminated(run_id)
