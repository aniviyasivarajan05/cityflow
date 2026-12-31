"""Three ways to decide which readings are unusual: rules, an Isolation Forest and both.

All of them only consider slow readings of two kinds, a sudden drop and congestion, so that
they are compared on the same task.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace

import numpy as np
from sklearn.ensemble import IsolationForest

from alerts.config import Settings
from alerts.indicators import FEATURES, Indicators
from data_pipeline.levels import CONGESTED_RATIO, LEVEL_LIMITS

# From this share of free flow on, the level is "free" and never unusual.
FREE_RATIO = LEVEL_LIMITS[-1]
# The least that a reading must show to be considered by any method
LEAST_DEVIATION = 1.0
LEAST_FALL = 0.1


@dataclass(frozen=True)
class Limits:
    """What a method needs to raise an alert. Chosen on the validation period."""

    method: str
    deviation: float = LEAST_DEVIATION
    fall: float = LEAST_FALL
    usual_congestion: float = 1.0
    score: float = -np.inf
    readings: int = 2
    # Whether the combination needs the rules and the forest, or one of them
    either: bool = False

    def but(self, **changes: float | int | str) -> "Limits":
        return replace(self, **changes)


@dataclass(frozen=True)
class Flags:
    """Unusual readings by kind, and those with which an open alert continues."""

    drop: np.ndarray
    congestion: np.ndarray
    lasting: np.ndarray


def find_candidates(values: Indicators) -> np.ndarray:
    """Slow readings that are either congested or follow a drop. Missing ones never are."""
    return (
        (values.deviation >= LEAST_DEVIATION)
        & (values.flow_ratio < FREE_RATIO)
        & ((values.fall >= LEAST_FALL) | (values.flow_ratio < CONGESTED_RATIO))
    )


def collect_features(values: Indicators, chosen: tuple[np.ndarray, np.ndarray]) -> np.ndarray:
    """One row of indicators for each chosen reading.

    A sensor without a neighbour or without earlier readings gets the value that says least:
    its own ratio, or no change.
    """
    own = values.normal_ratio[chosen]
    columns = []
    for name in FEATURES:
        column = getattr(values, name)[chosen]
        substitute = own if name in ("upstream", "downstream") else 0
        columns.append(np.where(np.isfinite(column), column, substitute))
    return np.stack(columns, axis=1).astype(np.float32)


class Forest:
    """An Isolation Forest that learned what ordinary readings look like."""

    def __init__(self, model: IsolationForest) -> None:
        self.model = model

    @classmethod
    def learn(cls, parts: Sequence[Indicators], settings: Settings) -> "Forest":
        """Learn from a random sample of all readings, usual and unusual, without labels."""
        rng = np.random.default_rng(settings.seed)
        rows = []
        for values in parts:
            known = np.flatnonzero(
                np.isfinite(values.normal_ratio) & np.isfinite(values.deviation)
            )
            count = min(settings.forest_readings // len(parts), len(known))
            chosen = np.sort(rng.choice(known, count, replace=False))
            rows.append(
                collect_features(values, np.unravel_index(chosen, values.speed.shape))
            )
        model = IsolationForest(
            n_estimators=settings.forest_trees,
            max_samples=min(settings.forest_sample, sum(map(len, rows))),
            random_state=settings.seed,
        )
        return cls(model.fit(np.concatenate(rows)))

    def score(self, values: Indicators) -> np.ndarray:
        """From 0 to 1, higher for readings that are easier to separate. Others are empty."""
        scores = np.full(values.speed.shape, -np.inf, dtype=np.float32)
        chosen = np.nonzero(find_candidates(values))
        if len(chosen[0]):
            scores[chosen] = -self.model.score_samples(collect_features(values, chosen))
        return scores


def flag(values: Indicators, limits: Limits, scores: np.ndarray | None = None) -> Flags:
    """Mark unusual readings. Without a score limit, only the rules decide."""
    candidates = find_candidates(values)
    congested = values.flow_ratio < CONGESTED_RATIO
    unusual = candidates & (values.deviation >= limits.deviation)
    drop = unusual & (values.fall >= limits.fall)
    congestion = unusual & congested & (values.usual_congestion <= limits.usual_congestion)
    # An alert ends when the speed is close to normal again, not at its first recovery.
    lasting = (values.deviation >= limits.deviation / 2) & (values.flow_ratio < FREE_RATIO)
    if limits.method == "rules":
        return Flags(drop, congestion, lasting)
    if scores is None:
        raise ValueError("This method needs the scores of the forest")
    remarkable = candidates & (scores >= limits.score)
    if limits.either:
        return Flags(
            drop | (remarkable & (values.fall >= LEAST_FALL)),
            congestion | (remarkable & congested),
            lasting | remarkable,
        )
    return Flags(drop & remarkable, congestion & remarkable, lasting)
