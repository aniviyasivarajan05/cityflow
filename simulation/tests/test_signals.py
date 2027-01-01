"""Rules, plans and measurements of signals, without a simulation of traffic."""

import dataclasses
import random

import pytest

from simulation.errors import SimulationError
from simulation.signal_plans import (
    ACTUATED,
    DEFAULT,
    FIXED,
    MAX_PRESSURE,
    NEED_DETECTORS,
    PLANS,
    ActuatedControl,
    ApproachVolume,
    MaxPressureControl,
    Reading,
    SignalHead,
    SignalPlan,
    build_plans,
    calculate_cycle,
    calculate_fixed_plan,
    calculate_pressures,
    check_states,
    get_flow_ratios,
    list_greens,
    split_green,
)
from simulation.signal_run import ApproachMeter, Seen
from simulation.signal_study import add_volumes, choose_value, summarise_greens
from simulation.signals import (
    Approach,
    Link,
    Rules,
    SignalJunction,
    build_phases,
    check_phases,
    check_settings,
    clear_crossings,
    get_crossing_seconds,
    read_signal_settings,
)

SETTINGS = read_signal_settings()
RULES = Rules.of(SETTINGS)


def create_links(*foes: tuple[int, int], roads: str = "ABC") -> tuple[Link, ...]:
    pairs = {(a, b) for a, b in foes} | {(b, a) for a, b in foes}
    return tuple(
        Link(i, road, 0, f"to-{road}", frozenset(b for a, b in pairs if a == i))
        for i, road in enumerate(roads)
    )


def create_junction(count: int = 3, lanes: int = 1) -> SignalJunction:
    """Roads that all conflict, each with a phase of its own."""
    roads = "ABCD"[:count]
    pairs = [(a, b) for a in range(count) for b in range(a)]
    links = create_links(*pairs, roads=roads)
    return SignalJunction(
        key="test",
        signal="test",
        kind="mapped",
        nodes=("node",),
        links=links,
        approaches={
            road: Approach(road, road, lanes, 7.0, False, {f"{road}_0": 0.0}) for road in roads
        },
        exits={f"to-{road}": (f"to-{road}_0",) for road in roads},
        phases=tuple(frozenset({i}) for i in range(count)),
        durations=(42,) * count,
    )


def create_volumes(junction: SignalJunction, *units: float) -> dict[str, ApproachVolume]:
    return {
        road: ApproachVolume(value, value, {f"to-{road}": value})
        for road, value in zip(junction.approaches, units, strict=True)
    }


def create_plans(junction: SignalJunction) -> dict[str, SignalPlan]:
    units = [600, 300, 200, 100][: len(junction.approaches)]
    return build_plans(junction, create_volumes(junction, *units), SETTINGS, 3, 5)


# Settings


def test_every_value_has_a_source_and_the_seeds_are_separate():
    runs = SETTINGS.runs
    assert not set(runs["tuning_seeds"]) & set(runs["comparison_seeds"])
    assert len(set(runs["comparison_seeds"])) >= 5
    assert runs["limit_minutes"] <= 90
    assert all(row["source"] for row in (SETTINGS.rules | SETTINGS.design).values())


@pytest.mark.parametrize(
    ("runs", "message"),
    [
        ({"tuning_seeds": [111]}, "same seed"),
        ({"comparison_seeds": [111, 112]}, "at least 5"),
    ],
)
def test_wrong_seeds_are_refused(runs, message):
    settings = dataclasses.replace(SETTINGS, runs=SETTINGS.runs | runs)
    with pytest.raises(SimulationError, match=message):
        check_settings(settings)


def test_the_version_changes_with_the_rules():
    rules = SETTINGS.rules | {"amber_s": SETTINGS.rules["amber_s"] | {"value": 4}}
    assert dataclasses.replace(SETTINGS, rules=rules).version != SETTINGS.version


# Webster


def test_cycle_of_a_published_example():
    # University of Idaho, traffic signal lab manual, example on the cycle length: 17 seconds
    # lost in a cycle and flow ratios of 0.619 in total give a cycle of 80 seconds.
    assert calculate_cycle(17, 0.619) == pytest.approx(80, abs=0.1)


def test_cycle_and_green_of_an_example_calculated_by_hand():
    # Two phases with flow ratios of 0.3 and 0.2. Each phase loses 2 s at the start and 2 s of
    # all red, so L = 8 and C = (12 + 5) / 0.5 = 34, rounded up to 35. The shortest greens of
    # 10 s fit: 35 - 2 * 5 = 25 s of green, divided 3 : 2.
    plan = calculate_fixed_plan([0.3, 0.2], [10, 10], SETTINGS)
    assert plan.calculated_cycle == 34
    assert plan.cycle == 35
    assert plan.green == (15, 10)


def test_cycle_near_capacity_uses_the_longest_cycle():
    plan = calculate_fixed_plan([0.5, 0.45], [10, 10], SETTINGS)
    assert plan.calculated_cycle is None
    assert plan.cycle == 120
    assert max(plan.green) <= RULES.longest_green


def test_cycle_leaves_time_for_pedestrians():
    plan = calculate_fixed_plan([0.05, 0.05, 0.05], [13, 13, 13], SETTINGS)
    assert plan.cycle == 55
    assert min(plan.green) >= 13


def test_formula_refuses_more_traffic_than_fits():
    with pytest.raises(SimulationError):
        calculate_cycle(8, 1.0)


@pytest.mark.parametrize(
    ("total", "ratios", "expected"),
    [
        (60, [0.3, 0.3], (30, 30)),
        (60, [0.5, 0.01], (47, 13)),  # The short phase keeps its time for pedestrians.
        (100, [0.5, 0.1], (60, 40)),  # The long phase stops at the longest green.
        (45, [0.2, 0.2, 0.2], (15, 15, 15)),
        (40, [0.0, 0.0], (20, 20)),
    ],
)
def test_green_is_divided_within_the_limits(total, ratios, expected):
    count = len(ratios)
    assert split_green(total, ratios, [13] * count, [60] * count) == expected


def test_flow_ratio_uses_the_busiest_road_of_a_phase():
    junction = create_junction(2, lanes=2)
    assert get_flow_ratios(junction, create_volumes(junction, 1890, 378), SETTINGS) == [0.5, 0.1]


# Phases and pedestrians


def test_time_for_pedestrians():
    # 7 seconds to react and 7 metres at 1.2 metres a second
    assert get_crossing_seconds(7, SETTINGS) == 13
    junction = create_junction()
    assert junction.get_shortest_green(0, SETTINGS) == 13


def test_roads_without_conflict_share_a_phase():
    links = create_links((0, 1), (1, 2))
    assert build_phases(links, {"A": 10, "B": 20, "C": 5}) == [{1}, {0, 2}]


def test_phase_with_conflicting_roads_is_refused():
    junction = dataclasses.replace(create_junction(2), phases=(frozenset({0, 1}), frozenset({1})))
    with pytest.raises(SimulationError, match="conflicting"):
        check_phases(junction)


def test_road_with_green_for_some_ways_is_stopped_for_pedestrians():
    links = create_links(roads="AAB")
    assert clear_crossings(frozenset({0, 2}), links, ["A", "B"]) == {2}
    assert clear_crossings(frozenset({0, 1, 2}), links, ["A", "B"]) == {0, 1, 2}


# Safety of all plans


def drive(junction: SignalJunction, plan: SignalPlan, seconds: int, seed: int) -> list[str]:
    """States of a signal with random detectors."""
    rng, head, states = random.Random(seed), SignalHead(junction, plan, RULES), []
    for _ in range(seconds):
        states.append(head.state)
        roads = junction.approaches
        busy = rng.random()
        head.step(
            Reading(
                {road: rng.randrange(20) for road in roads},
                {road: rng.random() < busy for road in roads},
                {name: rng.randrange(5) for name in junction.exits},
            )
        )
    return states


@pytest.mark.parametrize("kind", PLANS)
@pytest.mark.parametrize("count", [2, 3])
def test_every_plan_keeps_the_rules(kind, count):
    junction = create_junction(count)
    plan = create_plans(junction)[kind]
    for seed in range(5):
        states = drive(junction, plan, 3000, seed)
        assert check_states(states, junction, plan, RULES) == []
        assert {phase for phase, _, _ in list_greens(states, junction)} == set(range(count))


def test_every_plan_has_the_same_limits():
    plans = create_plans(create_junction())
    assert {plan.shortest for plan in plans.values()} == {(13, 13, 13)}
    assert all(max(plan.longest) <= RULES.longest_green for plan in plans.values())


@pytest.mark.parametrize(
    ("states", "message"),
    [
        (["GG"], "together"),
        (["Gr", "rr", "rG"], "without amber"),
        (["Gr", "yr", "rr", "rr", "rG"], "seconds of amber"),
        (["Gr", "yr", "yr", "yr", "rr", "rG"], "too early"),
        (["Gr", *["yr"] * 3, "rr", "rr", "rG", *["ry"] * 3, "rr", "rr", "Gr"], "of green"),
    ],
)
def test_broken_rules_are_found(states, message):
    junction = create_junction(2)
    problems = check_states(states, junction, create_plans(junction)[FIXED], RULES)
    assert any(message in problem for problem in problems)


def test_ways_with_green_in_both_phases_keep_it():
    links = create_links((0, 1))
    junction = dataclasses.replace(
        create_junction(3), links=links, phases=(frozenset({0, 2}), frozenset({1, 2}))
    )
    head = SignalHead(junction, create_plans(junction)[FIXED], RULES)
    states = {head.step(Reading()) for _ in range(60)}
    assert states == {"GrG", "yrG", "rrG", "rGG", "ryG"}


# Decisions


def test_pressure_is_the_queue_before_minus_the_queue_beyond():
    junction = create_junction(2)
    plan = SignalPlan(
        MAX_PRESSURE, (13, 13), (60, 60), decision=5,
        turn_shares={"A": {"to-A": 1.0}, "B": {"to-B": 1.0}}, saturation={"A": 0.5, "B": 1.0},
    )
    reading = Reading({"A": 10, "B": 6}, {}, {"to-A": 2, "to-B": 5})
    assert calculate_pressures(junction, plan, reading) == [4.0, 1.0]


def test_max_pressure_serves_the_higher_pressure_at_a_decision():
    junction = create_junction(3)
    control = MaxPressureControl(create_plans(junction)[MAX_PRESSURE], junction, RULES)
    busy = Reading({"A": 1, "B": 2, "C": 9})
    assert control.choose(0, 12, busy) is None  # Before the shortest green
    assert control.choose(0, 13, busy) == 2
    assert control.choose(0, 14, busy) is None  # Between two decisions
    assert control.choose(0, 18, Reading({"A": 9, "C": 1})) is None
    # A full road beyond the junction takes the pressure away.
    assert control.choose(0, 13, Reading({"B": 3, "C": 9}, {}, {"to-C": 9})) == 1


def test_max_pressure_does_not_forget_a_quiet_road():
    junction = create_junction(3)
    head = SignalHead(junction, create_plans(junction)[MAX_PRESSURE], RULES)
    states = []
    for _ in range(2000):
        states.append(head.state)
        head.step(Reading({"A": 30, "B": 20, "C": 0}))
    red = longest = 0
    for state in states:
        red = 0 if state[2] == "G" else red + 1
        longest = max(longest, red)
    assert longest <= RULES.longest_red


def test_actuated_green_ends_at_a_gap():
    junction = create_junction(2)
    control = ActuatedControl(create_plans(junction)[ACTUATED], junction)
    assert [control.choose(0, s, Reading({}, {"A": True})) for s in (1, 2, 3)] == [None] * 3
    # A vehicle on the other road does not hold the green.
    waiting = Reading({}, {"B": True})
    assert [control.choose(0, s, waiting) for s in (4, 5, 6)] == [None, None, 1]


def test_plans_that_need_detectors():
    assert set(NEED_DETECTORS) == {DEFAULT, ACTUATED, MAX_PRESSURE}


def test_tuning_keeps_the_first_value_unless_another_is_clearly_better():
    assert choose_value([(3, [100, 101, 102]), (2, [90, 112, 95])]) == 3
    assert choose_value([(3, [100, 101, 102]), (2, [90, 91, 92.5])]) == 2


# Measurements


def test_waiting_stops_queue_and_throughput():
    meter = ApproachMeter((10, 20))
    passed: dict[str, tuple[str, str]] = {}
    for second in range(25):
        seen = []
        if second < 15:  # Stands from second 8 to 12, and passes at second 15
            seen.append(Seen("a", 5.0, 0.0 if 8 <= second <= 12 else 5.0))
        if second >= 12:  # Stands until the end
            seen.append(Seen("b", 9.0, 0.0))
        if second < 16:  # At a bus stop, and then parks
            seen.append(Seen("c", 20.0, 0.0, stopped=True))
        if second == 15:
            passed["a"] = ("north", "car")
        meter.step(second, seen, passed.get)
    result = meter.summarise()
    assert result["vehicles"] == 1
    assert result["wait_s"] == 5
    assert result["stops"] == 1
    assert result["longest_wait_s"] == 8  # Seconds 12 to 19 of the vehicle that still waits
    assert result["queue"] == pytest.approx((3 + 8) / 10)
    assert result["longest_queue"] == 2
    assert result["turns"] == [["north", "car", 1]]


def test_vehicle_that_is_out_of_sight_for_a_moment_counts_once():
    meter = ApproachMeter((0, 100))
    for second in range(10):
        meter.step(second, [] if second == 5 else [Seen("a", 5, 0)], lambda number: None)
    meter.step(10, [], lambda number: ("north", "car"))
    assert meter.summarise()["vehicles"] == 1
    assert meter.summarise()["wait_s"] == 9


def test_volumes_are_averaged_and_weighted():
    volume = add_volumes(
        [[["x", "car", 10], ["y", "bus", 2]], [["x", "car", 20]]], {"car": 1, "bus": 3}, 2
    )
    assert (volume.vehicles, volume.car_units) == (16, 18)
    assert volume.exits == {"x": 15, "y": 1}


def test_summary_of_greens():
    greens = summarise_greens([[(0, 0, 20), (1, 25, 15)], [(0, 400, 30)]], 2)
    assert greens["phases"][0] == {"mean": 25, "shortest": 20, "longest": 30, "count": 1}
    assert greens["example"] == [[0, 0, 20], [1, 25, 15]]
