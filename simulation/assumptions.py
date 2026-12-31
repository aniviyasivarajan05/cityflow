"""Reads the assumptions, which are all kept in assumptions.toml."""

import hashlib
import json
import tomllib
from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from functools import cached_property
from pathlib import Path
from typing import Any

from data_pipeline.levels import CONGESTED_RATIO
from simulation.errors import SimulationError

ASSUMPTIONS_FILE = Path(__file__).with_name("assumptions.toml")

VEHICLES = ("two_wheeler", "autorickshaw", "car", "bus", "truck")
START_HOUR, END_HOUR = 6, 22
HOURS = END_HOUR - START_HOUR
INTERVAL_MINUTES = 15


@dataclass(frozen=True)
class Assumption:
    key: str
    label: str
    value: Any
    basis: str  # sourced or assumed
    reason: str
    source: str | None = None
    source_title: str | None = None


@dataclass(frozen=True)
class Assumptions:
    entries: Mapping[str, Assumption]

    def __getitem__(self, key: str) -> Any:
        try:
            return self.entries[key].value
        except KeyError:
            raise SimulationError(f"The assumption {key} is missing") from None

    @property
    def study_area(self) -> dict[str, float]:
        return self["study_area"]

    @property
    def seeds(self) -> list[int]:
        return self["runs.seeds"]

    @cached_property
    def vehicle_mix(self) -> dict[str, float]:
        return self.merge("demand.vehicle_mix_main", "demand.vehicle_mix_other")

    @cached_property
    def through_shares(self) -> dict[str, float]:
        return self.merge("demand.through_share_published", "demand.through_share_other")

    @cached_property
    def sizes(self) -> dict[str, list[float]]:
        return self.merge("vehicles.sizes_observed", "vehicles.sizes_other")

    @property
    def speed_factors(self) -> dict[str, float]:
        """Share of the stored speed that drivers aim for, by street."""
        entry = self["roadside.speed_factor"]
        return {name: entry["factor"] for name in entry["names"]}

    @property
    def start_seconds(self) -> int:
        """Start of the simulation, which includes the warm-up."""
        return START_HOUR * 3600 - self["runs.warm_up_minutes"] * 60

    @property
    def version(self) -> str:
        """Changes with every value."""
        values = {key: entry.value for key, entry in self.entries.items()}
        return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()[:12]

    def replace_values(self, change: Mapping[str, Any]) -> "Assumptions":
        """Other values for some keys. A table replaces only the entries that it names."""
        entries = dict(self.entries)
        for key, value in change.items():
            if key not in entries:
                raise SimulationError(f"The unknown assumption {key} cannot be changed")
            known = entries[key].value
            if isinstance(known, dict) and isinstance(value, dict):
                value = known | value
            entries[key] = replace(entries[key], value=value)
        return Assumptions(entries)

    def merge(self, *keys: str) -> dict[str, Any]:
        merged = {name: value for key in keys for name, value in self[key].items()}
        return {name: merged[name] for name in VEHICLES if name in merged}

    def to_list(self) -> list[dict[str, Any]]:
        return [asdict(entry) for entry in self.entries.values()]


def check(assumptions: Assumptions) -> None:
    """Refuse values that cannot be used, before a long run starts."""
    problems = []
    for entry in assumptions.entries.values():
        if entry.basis not in ("sourced", "assumed"):
            problems.append(f"{entry.key} is neither sourced nor assumed")
        if (entry.basis == "sourced") != bool(entry.source and entry.source_title):
            problems.append(f"{entry.key} needs a source if, and only if, it is sourced")
    shares = assumptions["demand.hourly_shares"]
    if len(shares) != HOURS or abs(sum(shares) - 1) > 1e-6 or min(shares) < 0:
        problems.append(f"demand.hourly_shares needs {HOURS} shares that add up to 1")
    if abs(sum(assumptions.vehicle_mix.values()) - 1) > 1e-6:
        problems.append("The vehicle mix does not add up to 1")
    for name, values in (
        ("mix", assumptions.vehicle_mix),
        ("share of through trips", assumptions.through_shares),
        ("size", assumptions.sizes),
        ("driving behaviour", assumptions["vehicles.driving"]),
    ):
        if missing := set(VEHICLES) - set(values):
            problems.append(f"The {name} is missing for {', '.join(sorted(missing))}")
    for period, directions in assumptions["demand.local_directions"].items():
        if abs(sum(directions) - 1) > 1e-6:
            problems.append(f"The directions of local trips in the {period} do not add up to 1")
    if assumptions["results.congestion_ratio"] != CONGESTED_RATIO:
        problems.append("results.congestion_ratio differs from shared/congestion-levels.json")
    if len(set(assumptions.seeds)) != len(assumptions.seeds) or not assumptions.seeds:
        problems.append("runs.seeds needs different seeds")
    if problems:
        raise SimulationError("The assumptions are not valid. " + "; ".join(problems))


def read_assumptions(path: Path = ASSUMPTIONS_FILE) -> Assumptions:
    try:
        rows = tomllib.loads(path.read_text(encoding="utf-8"))["assumption"]
        entries = [Assumption(**row) for row in rows]
    except (OSError, KeyError, TypeError, tomllib.TOMLDecodeError) as exc:
        raise SimulationError(f"{path.name} cannot be read: {exc}") from exc
    assumptions = Assumptions({entry.key: entry for entry in entries})
    if len(assumptions.entries) != len(entries):
        raise SimulationError("An assumption is listed twice")
    check(assumptions)
    return assumptions
