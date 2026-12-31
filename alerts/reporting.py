"""Writes the results of the evaluation as text."""

import logging
from typing import Any

from alerts.config import METHODS, AlertPaths
from alerts.errors import AlertsError
from alerts.simulated import read_results
from forecasting.reporting import build_table
from forecasting.state import read_json

logger = logging.getLogger(__name__)

NAMES = {"rules": "Rules", "forest": "Isolation Forest", "combined": "Combination"}
KINDS = {
    "blocked_lane": "Blocked lane",
    "blocked_direction": "Blocked direction",
    "slow_section": "Slow section",
}


def show_share(share: float | None) -> str:
    return "" if share is None else f"{100 * share:.1f}%"


def show_number(value: float | None, digits: int = 0) -> str:
    return "" if value is None else f"{value:.{digits}f}"


def compare_methods(choice: dict[str, Any], test: dict[str, Any]) -> list[str]:
    rows = []
    for name in METHODS:
        chosen, result = choice["methods"][name], test["methods"][name]
        rows.append(
            [
                NAMES[name] + (" (chosen)" if name == choice["selected"] else ""),
                show_share(chosen["share_found"]),
                show_number(chosen["alerts_per_sensor_day"], 3),
                show_share(result["all"]["share_found"]),
                show_number(result["alerts_per_sensor_day"], 3),
                show_number(result["all"]["median_delay_minutes"]),
                show_number(result["all"]["mean_delay_minutes"], 1),
            ]
        )
    header = [
        "Method",
        "Validation: found",
        "Alerts per sensor and day",
        "Test: found",
        "Alerts per sensor and day",
        "Median delay (min)",
        "Mean delay (min)",
    ]
    parts = ["## Comparison of the methods", build_table(header, rows)]
    for part, title in (
        ("size", "Size"),
        ("length", "Minutes"),
        ("shape", "Start"),
        ("size_and_length", "Size and minutes"),
    ):
        groups = test["methods"][METHODS[0]][part]
        rows = [
            [
                key.capitalize(),
                f"{groups[key]['events']:,}",
                *(show_share(test["methods"][name][part][key]["share_found"]) for name in METHODS),
                show_number(
                    test["methods"][choice["selected"]][part][key]["median_delay_minutes"]
                ),
            ]
            for key in groups
        ]
        header = [title, "Events", *(NAMES[name] for name in METHODS), "Median delay, chosen (min)"]
        parts.append(build_table(header, rows))
    faults = [
        [
            kind.replace("_", " ").capitalize(),
            minutes,
            str(row["events"]),
            show_share(row["share_found"]),
            show_number(row["median_delay_minutes"]),
        ]
        for kind, lengths in test["faults"].items()
        for minutes, row in lengths.items()
    ]
    parts += [
        "## Artificial sensor faults",
        build_table(["Fault", "Minutes", "Faults", "Found", "Median delay (min)"], faults),
    ]
    return parts


def describe_days(results: dict[str, Any]) -> list[str]:
    incidents = [
        [
            str(row["day"]),
            KINDS[row["kind"]],
            f"{row['start'] // 60:02d}:{row['start'] % 60:02d}",
            str(row["end"] - row["start"]),
            show_share(row["lowest_share_of_normal"]),
            "Found" if row["found"] else "Missed",
            show_number(row.get("delay_minutes")),
        ]
        for row in results["incidents"]
    ]
    days = [
        [str(row["day"]), str(row["alerts"]), str(row["matching"]), str(row["false"])]
        for row in results["days"]
    ]
    needed = [
        [
            str(row["days"]),
            show_number(row["false_alerts_per_day"], 2),
            show_number(row["standard_error"], 2),
        ]
        for row in results["days_needed"]
    ]
    header = [
        "Day",
        "Incident",
        "Start",
        "Minutes",
        "Lowest share of the normal speed",
        "Result",
        "Delay (min)",
    ]
    limits = results["limits"]
    return [
        "## Simulated incidents",
        f"{results['found']} found, {results['missed']} missed and {results['false']} other "
        f"alerts. Limits: at least {limits['deviation']:g} usual spreads and "
        f"{show_share(limits['loss'])} below normal, {limits['intervals']} intervals in a row, "
        f"slower than all but {show_share(limits['fluctuation'])} of the normal intervals.",
        build_table(header, incidents),
        build_table(["Day", "Alerts", "Of incidents", "False"], days),
        "### False alerts by the number of normal days",
        build_table(["Normal days", "False alerts per day", "Standard error"], needed),
    ]


def write_report(paths: AlertPaths) -> None:
    for path in (paths.choice, paths.test):
        if not path.exists():
            raise AlertsError(f"Run the earlier commands first. Missing: {path.name}")
    choice, test = read_json(paths.choice), read_json(paths.test)
    parts = [
        "# Unusual traffic",
        "Artificial events and simulated incidents are easier than, or different from, real "
        "incidents. The share of correct alerts in the real readings is unknown.",
        *compare_methods(choice, test),
        *describe_days(read_results(paths)),
    ]
    paths.report.write_text("\n\n".join(parts) + "\n", encoding="utf-8")
    logger.info("Report: %s", paths.report)
