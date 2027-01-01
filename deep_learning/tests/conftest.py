"""The synthetic data and the finished run of the other models are shared with their tests."""

import numpy as np
import pytest

from deep_learning.config import Choice, DeepSettings
from deep_learning.sequences import SequenceBuilder
from deep_learning.stages import STAGES, DeepWorkflow
from forecasting.datasets import find_windows, list_training_windows
from forecasting.features import FeatureBuilder, build_statistics
from forecasting.tests.conftest import engine, panel, settings, workflow  # noqa: F401


@pytest.fixture(scope="session")
def deep_settings() -> DeepSettings:
    return DeepSettings(
        seeds=(1, 2),
        threads=2,
        choices=(Choice(8, 3e-3), Choice(8, 1e-2)),
        training_windows=3_000,
        tuning_windows=1_000,
        check_windows=500,
        scaling_windows=2_000,
        epochs=2,
        tuning_epochs=1,
        batch=256,
        chunk=5_000,
    )


@pytest.fixture(scope="session")
def builder(panel) -> FeatureBuilder:  # noqa: F811
    return FeatureBuilder(panel, build_statistics(panel))


@pytest.fixture(scope="session")
def sequences(builder) -> SequenceBuilder:
    return SequenceBuilder(builder)


@pytest.fixture(scope="session")
def training(panel, builder, settings):  # noqa: F811
    usable = find_windows(panel, builder.statistics.free_flow[-1])
    return list_training_windows(panel, usable, settings)


@pytest.fixture(scope="session")
def few(training):
    return training[np.random.default_rng(0).choice(len(training), 600, replace=False)]


@pytest.fixture(scope="session")
def deep(workflow, deep_settings, tmp_path_factory) -> DeepWorkflow:  # noqa: F811
    """A complete run on synthetic data, shared because it takes most of the time."""
    deep = DeepWorkflow(workflow, deep_settings, tmp_path_factory.mktemp("deep"))
    for stage in STAGES:
        getattr(deep, stage)()
    return deep
