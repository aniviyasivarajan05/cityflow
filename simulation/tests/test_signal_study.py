"""The whole comparison on the small town, with a few minutes of traffic."""

import dataclasses
import json

import pytest
from sqlalchemy import Engine, text

from data_pipeline.storage.postgres import open_transaction
from simulation.errors import SimulationError
from simulation.signal_plans import FIXED, SignalPlan, check_states, list_greens
from simulation.signal_report import write_signal_report
from simulation.signal_storage import load_signals, save_signals
from simulation.signal_study import REFERENCE, RunKey, SignalStudy
from simulation.signals import (
    ChosenJunction,
    SignalCase,
    SignalNetwork,
    SignalSettings,
    list_inventory,
    read_signal_settings,
)
from simulation.stages import Workflow

MAPPED, ADDED = "120", "130"  # The fixture maps a signal at the first one only.


@pytest.fixture(scope="module")
def settings() -> SignalSettings:
    return dataclasses.replace(
        read_signal_settings(),
        tuning={"gap_s": [3], "decision_s": [5]},
        runs={
            "tuning_seeds": [1],
            "comparison_seeds": [2, 3],
            "warm_up_minutes": 5,
            "clearing_minutes": 5,
            "limit_minutes": 5,
            "run_limit_minutes": 2,
        },
        junctions=(
            ChosenJunction("east", "Eastern junction", MAPPED, "mapped", "Test"),
            ChosenJunction("south", "Southern junction", ADDED, "hypothetical", "Test"),
        ),
        cases=(SignalCase("evening", "Evening", "Test", (1020, 1035), 0),),
    )


@pytest.fixture(scope="module")
def study(workflow: Workflow, settings: SignalSettings) -> SignalStudy:
    study = SignalStudy(workflow, settings)
    study.tune()
    study.compare()
    return study


@pytest.fixture(scope="module")
def results(study: SignalStudy) -> dict:
    return json.loads(study.results.read_text(encoding="utf-8"))


def test_only_the_hypothetical_junction_changes_in_the_network(study: SignalStudy):
    before = SignalNetwork(study.workflow.paths.net)
    assert ADDED not in before.list_signals()
    assert set(study.network.list_signals()) == {*before.list_signals(), ADDED}
    assert set(study.network.edges) >= {n for n in before.edges if not n.startswith(":")}


def test_junctions_have_phases_without_conflicts(study: SignalStudy):
    for junction in study.junctions.values():
        assert junction.conflicts
        for phase in junction.phases:
            assert not any(phase.issuperset(pair) for pair in junction.conflicts)
        for approach in junction.outer:
            links = {link.index for link in junction.links if link.approach == approach.edge}
            # All ways of a road or none, so that people can cross it at red
            assert all(links <= phase or not links & phase for phase in junction.phases)


def test_every_seed_has_the_same_trips_for_every_plan(study: SignalStudy):
    for seed in (2, 3):
        files = {
            study.get_folder(RunKey("comparison", "evening", variant, seed)).trips.read_bytes()
            for variant in (REFERENCE, "mapped-fixed", "hypothetical-max_pressure")
        }
        assert len(files) == 1


def test_seeds_of_the_comparison_never_tune_a_plan(study: SignalStudy):
    runs = study.folder / "runs"
    seeds = {
        stage: {path.name for path in (runs / stage).glob("*/*/seed-*")}
        for stage in ("tuning", "comparison")
    }
    assert seeds == {"tuning": {"seed-1"}, "comparison": {"seed-2", "seed-3"}}
    changed = dataclasses.replace(
        study.settings, runs=study.settings.runs | {"comparison_seeds": [1, 2]}
    )
    other = SignalStudy(study.workflow, changed)
    (other.folder).mkdir(parents=True, exist_ok=True)
    (other.folder / "plans.json").write_text("{}", encoding="utf-8")
    with pytest.raises(SimulationError, match="used to tune"):
        other.compare()


def test_results_hold_every_plan_with_its_spread(results: dict):
    rows = {(row["scope"], row["plan"]): row for row in results["comparisons"]}
    assert len(rows) == 6
    for (scope, _), row in rows.items():
        travel = row["area"]["figures"]["travel_with_unfinished_s"]
        assert travel["seeds"] == 2
        assert travel["change"]["sd"] is not None
        assert row["verdict"] in ("better", "worse", "not_clear")
        assert {found["junction"] for found in row["approaches"]} == {
            "east" if scope == "mapped" else "south"
        }
    greens = results["greens"]["evening"]
    assert set(greens["east"]) == {"default", "fixed", "actuated", "max_pressure"}
    assert "default" not in greens["south"]


def test_shown_greens_follow_the_fixed_plan(results: dict):
    plan = results["plans"]["evening"]["east"]["fixed"]
    shown = results["greens"]["evening"]["east"]["fixed"]["phases"]
    assert [row["mean"] for row in shown] == plan["green"]


def test_vehicles_pass_the_signal(results: dict):
    counts = [
        found["vehicles"]["before"]["mean"]
        for row in results["comparisons"]
        for found in row["approaches"]
    ]
    assert sum(counts) > 0


def test_simulation_stops_at_the_time_limit(study: SignalStudy, tmp_path):
    settings = dataclasses.replace(study.settings, runs=study.settings.runs | {"limit_minutes": 0})
    settings = dataclasses.replace(settings, tuning={"gap_s": [2], "decision_s": [5]})
    other = SignalStudy(study.workflow, settings)
    with pytest.raises(SimulationError, match="longer than 0 minutes"):
        other.test()


def test_inventory_marks_guessed_signals(study: SignalStudy):
    inventory = list_inventory(study.workflow.matcher, study.network, [{"mapped": True}])
    kinds = {row["signal"]: row["kind"] for row in inventory["signals"]}
    assert kinds[MAPPED] == "mapped"
    # A signal that is not mapped is never listed as an existing one.
    assert kinds[ADDED] == "guessed"
    assert inventory["crossings"] == inventory["mapped_crossings"] == 1


def test_report_names_unclear_differences(study: SignalStudy, results: dict, tmp_path):
    path = tmp_path / "report.md"
    write_signal_report(path, results, study.settings)
    content = path.read_text(encoding="utf-8")
    assert "must not be used to set real signals" in content
    assert "Not clear with 2 repetitions" in content


def test_plan_can_be_read_again(results: dict):
    timing = results["plans"]["evening"]["east"]["fixed"]
    assert SignalPlan(**timing).kind == FIXED


def test_loading_twice_changes_nothing(study: SignalStudy, results: dict, engine: Engine):
    with pytest.raises(SimulationError, match="does not hold the road network"):
        load_signals(results, study, engine)
    with open_transaction(engine):
        pass  # Creates the tables, which the refused load has rolled back
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO network.networks (city, centre, radius_km, source, data_date, "
                "downloaded_at, sha256, results) VALUES ('Test', "
                "ST_SetSRID(ST_MakePoint(76, 10), 4326), 2, '{}', now(), now(), :sha, '{}')"
            ),
            {"sha": results["network_sha256"]},
        )
    assert load_signals(results, study, engine) > 0
    assert load_signals(results | {"generated_at": "2030-01-01T00:00:00Z"}, study, engine) == 0

    def count(table: str) -> int:
        with engine.connect() as connection:
            return connection.scalar(text(f"SELECT count(*) FROM simulation.{table}"))

    before = {name: count(name) for name in ("signal_junctions", "signal_plans")}
    assert before == {"signal_junctions": 2, "signal_plans": 7}
    assert count("signal_area_results") == 6

    # New results take the place of the earlier ones.
    changed = results | {"minutes": {"comparison": 1}}
    assert save_signals(changed, study.describe_settings(), engine) > 0
    assert count("signal_studies") == 1
    assert {name: count(name) for name in before} == before


def test_results_of_other_roads_are_refused(study: SignalStudy, results: dict, engine: Engine):
    with pytest.raises(SimulationError, match="other roads or settings"):
        load_signals(results | {"version": "other"}, study, engine)


def test_checks_are_part_of_every_run(study: SignalStudy):
    junction, plans = study.junctions["east"], study.get_reference()
    state = junction.describe_state(junction.phases[0])
    assert check_states([state] * 5, junction, plans["east"], study.rules) == []
    assert list_greens([state] * 5, junction) == [(0, 0, 5)]
