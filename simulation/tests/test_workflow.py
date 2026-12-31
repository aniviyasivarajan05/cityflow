from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import Engine, text

from conftest import SHA256, change
from data_pipeline.storage.postgres import open_transaction
from simulation import __main__ as cli
from simulation import stages, trials
from simulation.aggregation import MINUTES
from simulation.assumptions import check, read_assumptions
from simulation.demand import generate_trips, list_test_cars
from simulation.errors import SimulationError
from simulation.outputs import read_edges
from simulation.report import write_report
from simulation.runner import RunFolder, estimate_minutes, simulate_day
from simulation.stages import Workflow
from simulation.state import read_json
from simulation.storage import load_results
from simulation.sumo import run_program

TABLES = ("runs", "seed_runs", "segments", "segment_intervals", "network_intervals")


def fill_network(engine: Engine, workflow: Workflow, sha256: str = SHA256) -> None:
    """Store the roads of the study area as the data pipeline does."""
    with open_transaction(engine) as cursor:
        cursor.execute(
            "INSERT INTO network.networks (city, centre, radius_km, source, data_date, "
            "downloaded_at, sha256, results) VALUES ('Testville', "
            "ST_SetSRID(ST_MakePoint(76, 10), 4326), 1, '{}', now(), now(), %s, '{}') "
            "RETURNING id",
            (sha256,),
        )
        network = cursor.fetchone()[0]
        ends = {}
        for segment in workflow.study.segments:
            ends |= {segment.start: segment.points[0], segment.end: segment.points[-1]}
        for number, location in ends.items():
            cursor.execute(
                "INSERT INTO network.junctions VALUES (%s, %s, %s, 'junction', 3, NULL, '[]', "
                "true, 0, NULL, ST_SetSRID(ST_MakePoint(%s, %s), 4326))",
                (network, number, number // 10, *location),
            )
        for segment in workflow.study.segments:
            line = ", ".join(f"{x} {y}" for x, y in segment.points)
            cursor.execute(
                "INSERT INTO network.segments VALUES (%s, %s, %s, %s, %s, %s, 'primary', NULL, "
                "NULL, '', %s, false, 2, true, 40, true, false, true, false, false, 0, %s, true, "
                "ST_GeomFromText(%s, 4326))",
                (
                    network,
                    segment.id,
                    segment.osm_way_id,
                    segment.start,
                    segment.end,
                    segment.road_class,
                    segment.oneway,
                    segment.length_m,
                    f"LINESTRING({line})",
                ),
            )


def count_rows(engine: Engine) -> dict[str, int]:
    with engine.connect() as connection:
        return {
            name: connection.execute(text(f"SELECT count(*) FROM simulation.{name}")).scalar()
            for name in TABLES
        }


def test_results_cover_every_segment_and_interval(workflow: Workflow) -> None:
    table = pd.read_parquet(workflow.paths.intervals)
    segments = pd.read_parquet(workflow.paths.segments)
    assert len(segments) == 16
    assert segments["problem"].isna().all()
    assert len(table) == 16 * len(MINUTES)
    assert not table.duplicated(["segment_id", "minute"]).any()
    assert table["minute"].min() == 6 * 60
    ratio = table["speed_ratio"].dropna()
    assert ratio.between(0, 1.6).all()


def test_the_summary_reports_problems(workflow: Workflow) -> None:
    summary = read_json(workflow.paths.summary)
    assert [run["seed"] for run in summary["seeds"]] == [1, 2]
    for run in summary["seeds"]:
        assert run["requested"] == run["inserted"] + run["never_entered"]
        trips = run["demand"]["trips"] + run["demand"]["warm_up_trips"]
        # The test cars are not part of the demand.
        assert run["requested"] == trips + run["test_cars"]
        assert run["crossing_groups"] > 0
        for name in ("teleported", "collisions", "unfinished", "gridlock_minutes"):
            assert run[name] >= 0
    assert summary["network"]["ring"]["clockwise"]
    assert summary["network"]["gates"]["closed"] == 1


def test_the_same_seed_gives_the_same_traffic(workflow: Workflow, tmp_path: Path) -> None:
    trips = workflow.make_trips(1)
    folder = RunFolder(tmp_path / "again")
    cars = list_test_cars(workflow.ring, workflow.assumptions)
    simulate_day(
        workflow.paths.net, folder, trips, workflow.assumptions, 1, workflow.signals, cars
    )
    first = read_edges(workflow.get_folder("seed-1").edges)
    pd.testing.assert_frame_equal(first, read_edges(folder.edges))
    assert not first.equals(read_edges(workflow.get_folder("seed-2").edges))


def test_finished_runs_are_kept(workflow: Workflow, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("simulation.runner.run_program", lambda *_: pytest.fail("ran again"))
    workflow.simulate()


def test_changed_trips_are_simulated_again(workflow: Workflow, tmp_path: Path) -> None:
    trips = generate_trips(workflow.terminals, workflow.assumptions, 1).head(50)
    folder = RunFolder(tmp_path / "run")
    arguments = (workflow.assumptions, 1)
    first = simulate_day(workflow.paths.net, folder, trips, *arguments)
    second = simulate_day(workflow.paths.net, folder, trips.head(40), *arguments)
    assert (first["requested"], second["requested"]) == (50, 40)


def test_every_trip_has_a_route(workflow: Workflow) -> None:
    for run in read_json(workflow.paths.summary)["seeds"]:
        assert run["never_entered"] == 0
    assert "No route" not in workflow.get_folder("seed-1").log.read_text(encoding="utf-8")


def test_other_assumptions_get_a_folder_of_their_own(workflow: Workflow) -> None:
    other = Workflow(
        workflow.paths,
        workflow.network_paths,
        change(workflow.assumptions, demand__daily_trips=1300),
    )
    assert other.get_folder("seed-1").path != workflow.get_folder("seed-1").path


def test_runs_that_would_take_too_long_do_not_start(
    workflow: Workflow, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stages, "MOST_MINUTES", 0)
    monkeypatch.setattr(workflow, "test", lambda: {"total_minutes": 61.0})
    with pytest.raises(SimulationError, match="about 61 minutes"):
        workflow.simulate()


def test_the_estimate_grows_with_trips_and_batches(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("simulation.runner.count_workers", lambda: 3)
    test = {
        "wall_seconds": 10,
        "statistics": {"vehicle_seconds": 1000, "inserted": 10},
    }
    estimate = estimate_minutes([test], days=5, extra_steps=0, trips=600)
    assert estimate["minutes_per_day"] == 10
    assert estimate["total_minutes"] == 20


def test_loading_twice_changes_nothing(workflow: Workflow, engine: Engine) -> None:
    fill_network(engine, workflow)
    first = load_results(workflow.paths, engine)
    counts = count_rows(engine)
    assert counts == {
        "runs": 1,
        "seed_runs": 2,
        "segments": 16,
        "segment_intervals": 16 * len(MINUTES),
        "network_intervals": len(MINUTES),
    }
    assert first["changed_rows"] == sum(counts.values())
    assert load_results(workflow.paths, engine)["changed_rows"] == 0
    assert count_rows(engine) == counts


def test_an_interrupted_load_keeps_the_earlier_results(
    workflow: Workflow, engine: Engine
) -> None:
    """The settings of the Digital Twin change in the same transaction."""
    fill_network(engine, workflow)
    load_results(workflow.paths, engine)
    with engine.begin() as connection:
        connection.execute(text("UPDATE simulation.runs SET version = 'earlier'"))
    counts = count_rows(engine)

    def fail(cursor: object) -> int:
        raise SimulationError("interrupted")

    with pytest.raises(SimulationError, match="interrupted"):
        load_results(workflow.paths, engine, also=fail)
    with engine.connect() as connection:
        version = connection.execute(text("SELECT version FROM simulation.runs")).scalar()
    assert version == "earlier"
    assert count_rows(engine) == counts
    assert load_results(workflow.paths, engine, also=lambda cursor: 3)["changed_rows"] == 4


def test_results_of_other_roads_are_not_loaded(
    workflow: Workflow, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "load_results", lambda *_, **__: pytest.fail("loaded"))
    monkeypatch.setitem(workflow.__dict__, "version", "other")
    with pytest.raises(SimulationError, match="other roads or assumptions"):
        cli.run_load(workflow)


def test_results_need_the_same_road_network(workflow: Workflow, engine: Engine) -> None:
    fill_network(engine, workflow, sha256="another")
    with pytest.raises(SimulationError, match="does not hold the road network"):
        load_results(workflow.paths, engine)


def test_the_report_names_the_method_and_the_problems(workflow: Workflow) -> None:
    write_report(workflow.paths)
    report = workflow.paths.report.read_text(encoding="utf-8")
    for part in ("Nothing here is a measurement", "Seed 2", "never entered", "Guessed"):
        assert part in report


def test_a_failed_program_is_reported(tmp_path: Path) -> None:
    with pytest.raises(SimulationError, match="sumo failed: Error"):
        run_program("sumo", ["--net-file", str(tmp_path / "missing.xml")], tmp_path / "log")


def test_the_command_reports_missing_results(
    tmp_path: Path, workflow: Workflow, monkeypatch: pytest.MonkeyPatch
) -> None:
    empty = Workflow(
        type(workflow.paths)(tmp_path), workflow.network_paths, workflow.assumptions
    )
    monkeypatch.setattr(Workflow, "create", lambda: empty)
    assert cli.main(["load"]) == 1


def test_test_cars_measure_the_ring(workflow: Workflow) -> None:
    peaks = {row["peak"]: row for row in read_json(workflow.paths.summary)["ring"]}
    assert set(peaks) == {"morning", "midday", "evening"}
    for row in peaks.values():
        assert row["laps"] == 4  # Two hours with one car an hour, for two seeds
        assert 0 < row["journey_kmh"] < 60
        assert row["journey_kmh_sd"] is not None


def test_the_report_shows_the_ring_and_the_warnings(workflow: Workflow) -> None:
    write_report(workflow.paths)
    text = workflow.paths.report.read_text(encoding="utf-8")
    for title in ("Swaraj Round", "Warnings by junction", "Crossings and bus stops"):
        assert f"## {title}" in text
    assert "Journey speed of test cars" in text


def test_warnings_are_listed_by_junction(workflow: Workflow) -> None:
    lane = next(iter(workflow.matcher.network.edges)) + "_0"
    rows = pd.DataFrame(
        [("teleport", "yield", "car", lane), ("teleport", "jam", "car", lane)] * 2,
        columns=["kind", "reason", "vehicles", "lane"],
    )
    listed = workflow.describe_warnings([rows, rows.head(0)])
    assert len(listed) == 1
    assert listed[0]["per_seed"] == 2
    assert listed[0]["reasons"] == {"jam": 1, "yield": 1}
    assert len(pd.read_csv(workflow.paths.warnings)) == 2
    workflow.summarise()  # Restores the list of the real runs


def test_every_trial_changes_known_assumptions() -> None:
    known = read_assumptions()
    for trial in trials.read_trials():
        check(known.replace_values(trial.change))


def test_a_trial_replaces_only_the_named_entries() -> None:
    known = read_assumptions()
    changed = known.replace_values({"demand.shopping_streets": {"factor": 9.0}})
    before, after = (a["demand.shopping_streets"] for a in (known, changed))
    assert after == before | {"factor": 9.0}
    with pytest.raises(SimulationError, match="unknown assumption"):
        known.replace_values({"demand.unknown": 1})


def test_a_trial_reports_speeds_and_problems(
    workflow: Workflow, monkeypatch: pytest.MonkeyPatch
) -> None:
    trial = trials.Trial("busier", "demand", "More trips", {"demand.daily_trips": 1500}, (1,))
    monkeypatch.setattr(trials, "read_trials", lambda: [trial])
    results = trials.run_trials(workflow)
    assert results == read_json(workflow.paths.trials / "results.json")
    assert results[0]["change"] == {"demand.daily_trips": 1500}
    assert results[0]["area_kmh"] > 0
    assert results[0]["emergency_stops"] >= 0
