from dataclasses import replace

import pandas as pd
import pytest

from simulation import days
from simulation.days import (
    DayRunner,
    DaySettings,
    choose_unused_road,
    describe_incidents,
    draw_incidents,
    read_day_settings,
)
from simulation.errors import SimulationError
from simulation.stages import Workflow
from simulation.state import read_json


@pytest.fixture(scope="module")
def settings() -> DaySettings:
    """The real rules for a town with little traffic."""
    real = read_day_settings()
    return replace(
        real,
        normal={"seeds": [3]},
        incidents={
            **real.incidents,
            "seeds": [21],
            "periods": [["08:00", "08:30"], ["17:00", "17:30"]],
            "lengths_minutes": [60],
            "traffic": [[1, 5], [5, 1000]],
            "kinds": ["blocked_direction", "slow_section"],
        },
    )


@pytest.fixture(scope="module")
def runner(workflow: Workflow, settings: DaySettings) -> DayRunner:
    return DayRunner(workflow, settings)


def test_the_incidents_are_the_same_in_every_draw(runner: DayRunner) -> None:
    usual = runner.read_weekday().groupby(["segment_id", "minute"])["vehicles"].mean()
    first = draw_incidents(runner.workflow.matcher, usual, runner.settings)
    assert first == draw_incidents(runner.workflow.matcher, usual, runner.settings)
    assert [incident.kind for incident in first[21]] == ["blocked_direction", "slow_section"]
    assert len({incident.segment_id for incident in first[21]}) == 2


def test_the_real_settings_keep_incident_days_apart_from_normal_days() -> None:
    settings = read_day_settings()
    assert not set(settings.normal["seeds"]) & set(settings.incidents["seeds"])


def test_a_seed_cannot_be_used_twice(tmp_path) -> None:
    path = tmp_path / "incidents.toml"
    path.write_text("control = {}\nnormal = { seeds = [1] }\nincidents = { seeds = [1] }\n")
    with pytest.raises(SimulationError, match="share its seed"):
        read_day_settings(path)


def test_incidents_slow_their_road_and_are_stored_with_place_and_time(runner: DayRunner) -> None:
    summary = runner.run()
    paths = runner.workflow.paths
    assert summary == read_json(paths.days_summary)
    assert summary["normal_seeds"] == [1, 2, 3]

    normal = pd.read_parquet(paths.normal_days)
    unusual = pd.read_parquet(paths.incident_days)
    assert sorted(normal["seed"].unique()) == [1, 2, 3]
    assert list(unusual["seed"].unique()) == [21]
    keys = ["segment_id", "minute"]
    usual = normal.groupby(keys)["speed_ratio"].mean()
    slow = summary["incident_days"]["21"][1]
    during = unusual[
        (unusual["segment_id"] == slow["segment_id"])
        & unusual["minute"].between(slow["start"] + 15, slow["end"] - 15)
        & (unusual["vehicles"] > 0)
    ].set_index(keys)
    assert len(during)
    # The incident affects one direction, and the results combine both.
    assert during["speed_ratio"].mean() < 0.8 * usual.reindex(during.index).mean()
    # The vehicle that blocks a road stands there on purpose.
    stops = (paths.runs / runner.workflow.version / "incidents-21/stops.xml").read_text()
    assert 'id="incident-0"' in stops

    # Finished days are not simulated again.
    times = [run["wall_seconds"] for run in summary["runs"]]
    assert [run["wall_seconds"] for run in runner.run()["runs"]] == times


def test_the_weekday_keeps_its_own_seeds(runner: DayRunner, settings: DaySettings) -> None:
    other = DayRunner(runner.workflow, replace(settings, normal={"seeds": [2]}))
    with pytest.raises(SimulationError, match="already uses"):
        other.run()


def test_slow_sections_end(runner: DayRunner) -> None:
    text = describe_incidents(runner.incidents[21], runner.workflow.matcher, runner.settings)
    assert text.count("<variableSpeedSign") == 1 and 'speed="-1"' in text


def test_the_control_road_is_used_but_not_needed(runner: DayRunner) -> None:
    matcher = runner.workflow.matcher
    usual = pd.Series(5.0, index=sorted(matcher.by_segment))
    road = choose_unused_road(matcher, usual)
    assert not days.close_roads(matcher, (days.Closure(road),)).isolated
    with pytest.raises(SimulationError):
        choose_unused_road(matcher, usual * 0)
