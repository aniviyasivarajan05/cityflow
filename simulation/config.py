from dataclasses import dataclass
from pathlib import Path

from data_pipeline.config import PROJECT_ROOT


@dataclass(frozen=True)
class SimulationPaths:
    """Generated files. The data folder is ignored by Git."""

    root: Path = PROJECT_ROOT / "data" / "simulation"

    @property
    def network(self) -> Path:
        return self.root / "network"

    @property
    def osm(self) -> Path:
        """The roads of the study area in the format that netconvert reads."""
        return self.network / "area.osm.xml"

    @property
    def types(self) -> Path:
        return self.network / "roads.typ.xml"

    @property
    def net(self) -> Path:
        return self.network / "area.net.xml"

    @property
    def roadside(self) -> Path:
        """Crossings and bus stops as used in the simulation."""
        return self.network / "roadside.json"

    @property
    def segments(self) -> Path:
        """Stored segments of the study area with the outcome of the matching."""
        return self.network / "segments.parquet"

    @property
    def guessed_junctions(self) -> Path:
        return self.network / "guessed-junctions.csv"

    @property
    def network_results(self) -> Path:
        return self.network / "results.json"

    @property
    def runs(self) -> Path:
        return self.root / "runs"

    @property
    def results(self) -> Path:
        return self.root / "results"

    @property
    def intervals(self) -> Path:
        """One row per segment and interval over all seeds."""
        return self.results / "segment-intervals.parquet"

    @property
    def seed_intervals(self) -> Path:
        return self.results / "seed-intervals.parquet"

    @property
    def network_intervals(self) -> Path:
        return self.results / "network-intervals.parquet"

    @property
    def warnings(self) -> Path:
        """Overlaps, stuck vehicles and emergency stops by junction and vehicle type."""
        return self.results / "warnings.csv"

    @property
    def trials(self) -> Path:
        """Short runs with other settings."""
        return self.root / "trials"

    @property
    def scenarios(self) -> Path:
        """Runs of the Digital Twin with and without closed roads."""
        return self.root / "scenarios"

    @property
    def signals(self) -> Path:
        """Runs with different signal plans."""
        return self.root / "signals"

    @property
    def days(self) -> Path:
        """Further normal days and days with incidents."""
        return self.root / "days"

    @property
    def normal_days(self) -> Path:
        """One row per segment, interval and seed, with the seeds of the weekday."""
        return self.days / "normal-days.parquet"

    @property
    def incident_days(self) -> Path:
        return self.days / "incident-days.parquet"

    @property
    def days_summary(self) -> Path:
        return self.days / "summary.json"

    @property
    def summary(self) -> Path:
        return self.results / "summary.json"

    @property
    def report(self) -> Path:
        return self.results / "simulation-report.md"
