import json

import pytest

from alerts.config import METHODS, AlertPaths
from alerts.errors import AlertsError
from alerts.reporting import write_report

OUTCOME = {
    "events": 40,
    "share_found": 0.5,
    "median_delay_minutes": 15.0,
    "mean_delay_minutes": 17.5,
}
NOT_FOUND = {**OUTCOME, "share_found": 0.0, "median_delay_minutes": None}


def write(path, content) -> None:
    path.write_text(json.dumps(content), encoding="utf-8")


def test_the_report_needs_the_results(tmp_path) -> None:
    with pytest.raises(AlertsError, match="choice.json"):
        write_report(AlertPaths(tmp_path))


def test_the_report_has_the_results_of_both_sources(tmp_path) -> None:
    paths = AlertPaths(tmp_path)
    chosen = {"share_found": 0.6, "alerts_per_sensor_day": 0.12}
    write(paths.choice, {"selected": "rules", "methods": {name: chosen for name in METHODS}})
    result = {
        "all": OUTCOME,
        "alerts_per_sensor_day": 0.13,
        "size": {"small": OUTCOME},
        "length": {"15": OUTCOME},
        "shape": {"sudden": OUTCOME},
        "size_and_length": {"small 15": OUTCOME},
    }
    faults = {"missing_data": {"15": NOT_FOUND}}
    write(paths.test, {"methods": {name: result for name in METHODS}, "faults": faults})
    incident = {
        "day": 201,
        "kind": "blocked_lane",
        "start": 550,
        "end": 590,
        "lowest_share_of_normal": 0.655,
    }
    write(
        paths.simulated_results,
        {
            "found": 1,
            "missed": 1,
            "false": 2,
            "limits": {"deviation": 3, "loss": 0.2, "fluctuation": 0, "intervals": 2},
            "incidents": [
                {**incident, "found": True, "delay_minutes": 50},
                {**incident, "found": False},
            ],
            "days": [{"day": 201, "alerts": 3, "matching": 1, "false": 2}],
            "days_needed": [{"days": 5, "false_alerts_per_day": 2.1, "standard_error": 0.6}],
        },
    )
    write_report(paths)
    text = paths.report.read_text(encoding="utf-8")
    assert "| Rules (chosen) | 60.0% | 0.120 | 50.0% | 0.130 | 15 | 17.5 |" in text
    assert "| Missing data | 15 | 40 | 0.0% |  |" in text
    assert "| 201 | Blocked lane | 09:10 | 40 | 65.5% | Found | 50 |" in text
    assert "1 found, 1 missed and 2 other alerts" in text
    assert "easier than, or different from, real" in text
