import numpy as np
import pytest

from alerts.events import Event, Flags, find_faults, find_traffic_events, follow
from alerts.grouping import group_events, list_pairs, measure_neighbours
from alerts.historical import detect
from alerts.indicators import FEATURES, build_indicators
from alerts.methods import Forest, Limits, find_candidates, flag
from alerts.readings import build_stream

DAY = 288
RULES = Limits("rules", 6, 0.2, 0.02, readings=2)


def mark(*texts: str) -> np.ndarray:
    """One column for each text, in which x marks a reading."""
    return np.array([[letter == "x" for letter in text] for text in texts]).T


@pytest.fixture
def quiet_night(historical) -> int:
    """A Tuesday at 11:00 local time in the test period, far from the rush hour."""
    calendar = historical.stream.calendar
    start, end = historical.stream.periods["test"]
    rows = np.arange(start + DAY, end)
    return int(rows[(calendar.hour[rows] == 11) & (calendar.weekday[rows] == 1)][0])


def find(historical, speed, start: int, end: int, limits: Limits = RULES) -> list[Event]:
    values = build_indicators(historical.stream, historical.profile, start, end, speed)
    scores = historical.forest.score(values)
    return detect(values, scores, limits, historical.settings, start)


# Alerts from marked readings


def test_an_alert_needs_readings_in_a_row_and_ends_after_quiet_ones() -> None:
    opening = mark("..x..xxx....xx....")
    assert follow(opening, opening, 2, 3) == [(0, 5, 6, 8), (0, 12, 13, 14)]


def test_a_short_recovery_does_not_split_an_alert() -> None:
    opening = mark("xx..xx......")
    assert follow(opening, opening, 2, 3) == [(0, 0, 1, 6)]


def test_an_alert_at_the_end_of_the_readings_is_kept() -> None:
    opening = mark("....", "..xx")
    assert follow(opening, opening, 2, 3, offset=100) == [(1, 102, 103, 104)]


def test_a_drop_before_the_detection_decides_the_kind() -> None:
    drop, congestion = mark("x......", "......."), mark(".xx....", "xxx....")
    events = find_traffic_events(Flags(drop, congestion, drop | congestion), 2, 3)
    assert [event.kind for event in events] == ["unusual_congestion", "sudden_drop"][::-1]


def test_detections_do_not_depend_on_later_readings() -> None:
    rng = np.random.default_rng(3)
    opening = rng.random((300, 5)) < 0.3
    whole = follow(opening, opening, 2, 3)
    for end in (50, 171, 240):
        part = follow(opening[:end], opening[:end], 2, 3)
        expected = {(c, s, d) for c, s, d, _ in whole if d < end}
        assert {(c, s, d) for c, s, d, _ in part} == expected


# Kinds of unusual traffic


def test_a_normal_day_with_its_rush_hour_raises_no_alert(historical, quiet_night) -> None:
    assert find(historical, None, quiet_night, quiet_night + DAY // 2) == []


def test_a_sudden_drop_is_found_within_two_readings(historical, quiet_night) -> None:
    speed = historical.stream.speed.copy()
    speed[quiet_night + 20 : quiet_night + 30, 2] *= 0.7
    events = find(historical, speed, quiet_night, quiet_night + 60)
    assert [(e.column, e.kind, e.start, e.detected) for e in events] == [
        (2, "sudden_drop", quiet_night + 20, quiet_night + 21)
    ]
    assert events[0].end == quiet_night + 30


def test_slowly_growing_congestion_at_an_unusual_time_is_another_kind(
    historical, quiet_night
) -> None:
    speed = historical.stream.speed.copy()
    share = np.concatenate([np.linspace(1, 0.55, 50), np.full(20, 0.55)])
    speed[quiet_night : quiet_night + 70, 3] *= share
    events = find(historical, speed, quiet_night, quiet_night + 90)
    assert [(e.column, e.kind) for e in events] == [(3, "unusual_congestion")]


def test_the_same_congestion_is_usual_in_the_rush_hour(historical, quiet_night) -> None:
    rush = quiet_night + 6 * 12
    normal = historical.stream.speed[rush, 3]
    assert normal < 0.6 * historical.profile.free_flow[3]
    assert find(historical, None, rush - 24, rush + 24) == []


def test_missing_and_stuck_sensors_are_separate_from_traffic() -> None:
    missing, stuck = mark("..xxxxx..", "xxx......"), mark("........x", ".........")
    events = find_faults(missing, stuck, missing_readings=4)
    assert events == [
        Event(0, "missing_data", 2, 5, 7),
        Event(0, "stuck_sensor", 8, 8, 9),
    ]


def test_missing_readings_never_count_as_slow(historical, quiet_night) -> None:
    speed = historical.stream.speed.copy()
    speed[quiet_night + 5 : quiet_night + 25] = np.nan
    assert find(historical, speed, quiet_night, quiet_night + 40) == []


# Methods


def test_every_method_finds_a_large_drop(historical, quiet_night) -> None:
    speed = historical.stream.speed.copy()
    speed[quiet_night + 20 : quiet_night + 40, 2] *= 0.3
    for name, row in historical.read_choice()["methods"].items():
        from alerts.historical import read_limits

        limits = read_limits(row["limits"])
        assert limits.method == name
        events = find(historical, speed, quiet_night, quiet_night + 60, limits)
        assert 2 in {event.column for event in events}, name


def test_the_forest_is_repeatable_and_rates_a_large_drop_higher(historical, quiet_night) -> None:
    speed = historical.stream.speed.copy()
    speed[quiet_night + 20 : quiet_night + 22, 2] *= 0.3
    speed[quiet_night + 20 : quiet_night + 22, 4] *= 0.8
    rows = quiet_night, quiet_night + 40
    values = build_indicators(historical.stream, historical.profile, *rows, speed)
    scores = historical.forest.score(values)
    assert scores[20, 2] > scores[20, 4] > 0
    assert (np.isfinite(scores) == find_candidates(values)).all()
    parts = [build_indicators(historical.stream, historical.profile, 1000, 4000)]
    first, second = (Forest.learn(parts, historical.settings).score(values) for _ in range(2))
    np.testing.assert_array_equal(first, second)


def test_the_combination_is_stricter_or_wider_than_the_rules(historical) -> None:
    start, _ = historical.stream.periods["test"]
    events = historical.build_trials("test", 5)[0]
    values, scores = events.changed, events.changed_scores
    limit = float(np.quantile(scores[np.isfinite(scores)], 0.9))
    rules = flag(values, RULES)
    both = flag(values, RULES.but(method="combined", score=limit), scores)
    either = flag(values, RULES.but(method="combined", score=limit, either=True), scores)
    assert not (both.drop & ~rules.drop).any() and both.drop.sum() < rules.drop.sum()
    assert not (rules.drop & ~either.drop).any() and either.drop.sum() > rules.drop.sum()
    with pytest.raises(ValueError):
        flag(values, RULES.but(method="forest"))
    assert start == events.offset


def test_indicators_ignore_all_later_readings(historical, history) -> None:
    panel, source = history
    row = panel.periods["test"][0] + 700
    changed = source.copy()
    changed[row + 1 :] = np.random.default_rng(0).uniform(5, 80, changed[row + 1 :].shape)
    stream = build_stream(panel, changed)
    first, second = (
        build_indicators(s, historical.profile, row - 200, row + 1)
        for s in (historical.stream, stream)
    )
    for name in FEATURES:
        np.testing.assert_array_equal(getattr(first, name), getattr(second, name), err_msg=name)
    assert historical.audit() == {
        "profiles_use_training_only": True,
        "indicators_ignore_the_future": True,
    }


# Groups

PAIRS = list_pairs(np.array([[-1], [0], [1], [-1]]), np.array([[1], [2], [-1], [-1]]))


def slow(column: int, start: int, end: int, detected: int | None = None) -> Event:
    return Event(column, "sudden_drop", start, detected or start + 1, end)


def test_neighbours_that_slow_down_at_about_the_same_time_are_one_group() -> None:
    groups = group_events([slow(0, 10, 20), slow(1, 12, 22), slow(2, 22, 30)], PAIRS, 15)
    assert len(groups) == 1
    assert (groups[0].start, groups[0].end, groups[0].columns) == (10, 30, [0, 1, 2])
    assert groups[0].first == slow(0, 10, 20)


def test_other_places_and_later_times_stay_apart() -> None:
    events = [slow(0, 10, 20), slow(3, 10, 20), slow(1, 40, 50), slow(2, 10, 20)]
    assert len(group_events(events, PAIRS, 15)) == 4


def test_an_alert_soon_after_another_at_the_same_place_continues_it() -> None:
    groups = group_events([slow(0, 10, 20), slow(0, 21, 30)], PAIRS, 15)
    assert len(groups) == 1 and groups[0].columns == [0]


def test_a_new_alert_can_connect_two_groups() -> None:
    assert len(group_events([slow(0, 10, 20), slow(2, 10, 20), slow(1, 12, 20)], PAIRS, 15)) == 1


def test_faults_are_grouped_by_their_start_and_never_with_traffic() -> None:
    faults = [Event(c, "missing_data", 10, 13, 20 + c) for c in (0, 3)]
    stuck = Event(1, "stuck_sensor", 10, 10, 20)
    later = Event(1, "missing_data", 11, 14, 20)
    groups = group_events([*faults, stuck, later, slow(0, 10, 20)], PAIRS, 15)
    assert sorted(len(group.events) for group in groups) == [1, 1, 1, 2]


def test_neighbours_are_compared_with_random_sensors() -> None:
    events = [slow(c, s, s + 5) for s in range(0, 1000, 50) for c in (0, 1)]
    result = measure_neighbours(events, PAIRS, 4, 15, 1)
    assert result["neighbour_share"] > 0.5 > result["random_share"]
