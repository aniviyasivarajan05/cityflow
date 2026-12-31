from dataclasses import replace

import numpy as np
import pytest

from alerts import describe
from alerts.artificial import (
    SIZES,
    ArtificialEvent,
    add_events,
    add_faults,
    draw_events,
    draw_faults,
    judge_events,
    summarise_outcomes,
)
from alerts.errors import AlertsError
from alerts.events import Event
from alerts.historical import TEST_SEED, VALIDATION_SEED, Historical
from forecasting.state import read_json

DAY = 288


# Artificial events


def test_artificial_events_change_a_copy_at_the_known_places_only(historical) -> None:
    speed = historical.stream.speed
    before = speed.copy()
    events = [
        ArtificialEvent(1, 1000, 1006, "large", 30, "sudden"),
        ArtificialEvent(2, 1000, 1012, "medium", 60, "gradual"),
    ]
    changed = add_events(speed, events)
    np.testing.assert_array_equal(speed, before)
    np.testing.assert_allclose(changed[1000:1006, 1], 0.3 * speed[1000:1006, 1], rtol=1e-5)
    ratio = changed[1000:1012, 2] / speed[1000:1012, 2]
    assert (np.diff(ratio[:6]) < 0).all()
    np.testing.assert_allclose(ratio[5:], 1 - SIZES["medium"], rtol=1e-5)
    places = np.argwhere((changed != speed) & np.isfinite(speed))
    assert {tuple(place) for place in places} == {
        (row, event.column) for event in events for row in range(event.start, event.end)
    }


def test_the_same_seed_draws_the_same_balanced_events(historical) -> None:
    stream = historical.stream
    known = np.isfinite(stream.speed)
    period = stream.periods["test"]
    first, second, other = (draw_events(stream, known, period, seed, (6, 22)) for seed in (1, 1, 2))
    assert first == second != other
    assert {event.size for event in first} == set(SIZES)
    days = [(event.column, stream.calendar.date[event.start]) for event in first]
    assert len(set(days)) == len(days)
    hours = stream.calendar.hour[[event.start for event in first]]
    assert ((hours >= 6) & (hours < 22)).all()


def test_events_during_an_existing_alert_are_not_judged() -> None:
    events = [ArtificialEvent(0, 10, 20, "small", 50, "sudden") for _ in range(1)]
    events += [replace(events[0], column=1), replace(events[0], column=2)]
    alerts = [
        Event(0, "sudden_drop", 10, 12, 20),
        Event(1, "sudden_drop", 8, 9, 20),
        Event(2, "sudden_drop", 25, 26, 30),
    ]
    outcomes, unclear = judge_events(events, alerts, [alerts[1]])
    assert unclear == 1
    assert [(o.found, o.delay_minutes) for o in outcomes] == [(True, 15), (False, None)]
    assert summarise_outcomes(outcomes)["share_found"] == 0.5
    assert summarise_outcomes([])["share_found"] is None


def test_artificial_faults_are_found_from_their_shortest_length_on(historical) -> None:
    faults = historical.evaluate_faults()
    assert faults["missing_data"]["15"]["found"] == 0
    assert faults["missing_data"]["30"]["share_found"] == 1
    assert faults["stuck_sensor"]["30"]["found"] == 0
    assert faults["stuck_sensor"]["360"]["share_found"] > 0.5  # Some lie in steady nights.
    known = np.isfinite(historical.stream.speed)
    drawn = draw_faults(known, historical.stream.periods["test"], 1, 2)
    before = historical.source_mph.copy()
    changed = add_faults(historical.source_mph, drawn)
    np.testing.assert_array_equal(historical.source_mph, before)
    assert (changed != before).any()


# Workflow


def test_limits_are_chosen_within_the_budget_and_simple_methods_win_ties(historical) -> None:
    choice = historical.read_choice()
    for row in choice["methods"].values():
        assert row["alerts_per_sensor_day"] <= historical.settings.alert_budget
    best = choice["methods"]
    gain = best["combined"]["share_found"] - best["rules"]["share_found"]
    if gain < historical.settings.least_gain:
        assert choice["selected"] != "combined"
    assert VALIDATION_SEED + historical.settings.copies < TEST_SEED


def test_the_choice_does_not_depend_on_the_test_period(
    historical, fresh, history, monkeypatch
) -> None:
    panel, source = history
    start = panel.periods["test"][0]
    changed = source.copy()
    changed[start:] = 20
    speed = panel.speed.copy()
    speed[start:] = 30
    other = Historical(
        lambda: (panel.with_speed(speed), changed),
        fresh.settings,
        fresh.paths,
        fresh.grid,
        workers=1,
    )
    first, second = historical.read_choice(), other.choose()
    for name in ("methods", "selected", "budgets", "day_types", "neighbours"):
        assert first[name] == second[name]


def test_the_test_period_is_used_once(historical) -> None:
    with pytest.raises(AlertsError, match="already evaluated"):
        historical.test()
    assert len(read_json(historical.paths.test_log)) == 1


def test_the_test_needs_a_choice_with_the_same_settings(fresh, historical) -> None:
    with pytest.raises(AlertsError, match="choose"):
        fresh.test()
    fresh.paths.choice.parent.mkdir(parents=True, exist_ok=True)
    fresh.paths.choice.write_text(historical.paths.choice.read_text())
    fresh.settings = replace(fresh.settings, quiet_readings=5)
    with pytest.raises(AlertsError, match="changed"):
        fresh.test()


def test_the_evaluation_reports_every_method_by_size(historical) -> None:
    result = read_json(historical.paths.test)
    for row in result["methods"].values():
        shares = [row["size"][size]["share_found"] for size in SIZES]
        assert shares == sorted(shares)
        assert sum(part["events"] for part in row["size"].values()) == row["all"]["events"]
        assert row["groups"] <= row["alerts"]


def test_the_replay_describes_faults_and_leaves_copied_days_out(historical, history) -> None:
    alerts = read_json(historical.paths.historical)["alerts"]
    faults = {alert["kind"]: alert for alert in alerts if alert["level"] is None}
    assert set(faults) == {"missing_data", "stuck_sensor"}
    lost = faults["missing_data"]
    assert lost["reason"] == "No usable reading arrived for 1 hour."
    assert lost["figures"]["duration_minutes"] == 60
    assert lost["started_at"] < lost["detected_at"] < lost["ended_at"]
    assert "exactly" in faults["stuck_sensor"]["reason"]
    copied = history[0].index[[85 * DAY, 86 * DAY]]
    for alert in alerts:
        for sensor in alert["sensors"]:
            inside = copied[0].isoformat() <= sensor["started_at"] < copied[1].isoformat()
            assert not (sensor["id"] == "1006" and inside)
    assert len({alert["key"] for alert in alerts}) == len(alerts)


def test_a_jam_at_neighbours_becomes_one_alert_with_a_reason(
    historical, change_readings, tmp_path
) -> None:
    calendar = historical.stream.calendar
    start = historical.stream.periods["test"][0]
    rows = np.arange(start + DAY, start + 8 * DAY)
    noon = int(rows[(calendar.hour[rows] == 11) & (calendar.weekday[rows] == 1)][0])

    def slow_down(source) -> None:
        source[noon : noon + 12, 2] *= 0.4
        source[noon + 2 : noon + 12, 3] *= 0.4

    paths = replace(historical.paths, root=tmp_path)
    paths.choice.write_text(historical.paths.choice.read_text())
    other = Historical(
        lambda: change_readings(slow_down), historical.settings, paths, historical.grid, workers=1
    )
    time = other.stream.index[noon].isoformat()
    alert = next(a for a in other.replay()["alerts"] if a["started_at"] == time)
    assert alert["kind"] == "sudden_drop"
    assert {sensor["id"] for sensor in alert["sensors"]} == {"1003", "1004"}
    assert (alert["level"], alert["severity"]) == ("severe", "high")
    assert alert["reason"].startswith("The speed fell from about ")
    assert alert["reason"].endswith("1 neighbouring sensor was unusually slow as well.")
    assert "Monday" in alert["reason"]
    chart = alert["series"]
    assert len({len(values) for values in chart.values()}) == 1
    lowest = min(value for value in chart["actual_kmh"] if value is not None)
    assert lowest == alert["figures"]["lowest_speed_kmh"]
    # Accidents are never claimed.
    assert "accident" not in alert["reason"].lower()


def test_severity_follows_level_length_and_places() -> None:
    severe, congested, slow = np.zeros(6, int), np.ones(6, int), np.full(6, 2)
    assert describe.rate_traffic([severe], 5) == "high"
    assert describe.rate_traffic([severe[:2]], 5) == "medium"
    assert describe.rate_traffic([severe[:1], congested[:1], congested[:1]], 5) == "high"
    assert describe.rate_traffic([congested], 5) == "medium"
    assert describe.rate_traffic([congested[:2], slow], 5) == "low"
    assert [describe.rate_fault(*v) for v in ((60, 1), (180, 1), (30, 10), (1440, 1))] == [
        "low",
        "medium",
        "medium",
        "high",
    ]
    assert describe.tell_duration(200) == "3 hours 20 minutes"
    assert describe.tell_duration(61) == "1 hour 1 minute"
