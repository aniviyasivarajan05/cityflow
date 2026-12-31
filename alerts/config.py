"""Limits and settings of the detection. docs/alerts.md explains each choice."""

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from data_pipeline.config import PROJECT_ROOT

HISTORICAL, SIMULATED = "historical_replay", "simulated"
METHODS = ("rules", "forest", "combined")
# Part of every version. Raise it when a change of the code alters results.
METHOD_VERSION = 1


@dataclass(frozen=True)
class Settings:
    """Fixed values, chosen by judgement and never on the test period."""

    seed: int = 42
    # Learning of the Isolation Forest
    forest_trees: int = 200
    forest_readings: int = 200_000
    forest_sample: int = 1_024
    # An alert ends after this many readings without unusual traffic.
    quiet_readings: int = 3
    # A gap of 15 minutes or less is common and says little, so it raises no alert.
    missing_readings: int = 4
    # Only sensors whose alerts are this close in time can belong to one group.
    group_minutes: int = 15
    # Every method may raise this many alerts for each sensor and day. The methods are
    # compared at the same number, because more alerts always find more events.
    alert_budget: float = 0.15
    # A more complicated method must find this much more, as a share of all events. Alerts of
    # the rules can also be explained, unlike those that rest on a score.
    least_gain: float = 0.01
    # Artificial events
    copies: int = 2
    faults_each: int = 40
    first_hour: int = 6
    last_hour: int = 22

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AlertPaths:
    """Generated files. The data folder is ignored by Git."""

    root: Path = PROJECT_ROOT / "data" / "alerts"

    @property
    def choice(self) -> Path:
        """Settings chosen on the validation period."""
        return self.root / "choice.json"

    @property
    def test(self) -> Path:
        return self.root / "test.json"

    @property
    def test_log(self) -> Path:
        return self.root / "test-evaluations.json"

    @property
    def historical(self) -> Path:
        return self.root / "historical-alerts.json"

    @property
    def simulated(self) -> Path:
        return self.root / "simulated-alerts.json"

    @property
    def simulated_results(self) -> Path:
        return self.root / "simulated-results.json"

    @property
    def report(self) -> Path:
        return self.root / "alerts-report.md"
