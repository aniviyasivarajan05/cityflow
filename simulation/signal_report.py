"""Writes the signal comparison as tables."""

from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from simulation.signals import SignalSettings

AREA_ROWS = (
    ("travel_with_unfinished_s", "Travel time of all trips (s)"),
    ("delay_s", "Delay of finished trips (s)"),
    ("queue_m", "Queues in the whole area (m)"),
    ("not_completed", "Trips without an end"),
)
APPROACH_ROWS = (
    ("wait_s", "Average wait (s)"),
    ("longest_wait_s", "Longest wait (s)"),
    ("queue", "Average queue"),
    ("longest_queue", "Longest queue"),
    ("stops", "Stops per vehicle"),
    ("vehicles", "Vehicles"),
)
VERDICTS = {"better": "Better", "worse": "Worse", "not_clear": "Not clear"}


def write_table(head: Sequence[str], rows: Iterable[Sequence[Any]]) -> list[str]:
    lines = [f"| {' | '.join(head)} |", f"|{' --- |' * len(head)}"]
    return [*lines, *(f"| {' | '.join(map(str, row))} |" for row in rows), ""]


def describe(found: Mapping[str, Any]) -> str:
    """Before, after and the change with its standard deviation."""
    before, after, change = (found[name] for name in ("before", "after", "change"))
    if change["mean"] is None:
        return "no value"
    note = "" if found["clear"] else f". Not clear with {found['seeds']} repetitions"
    return (
        f"{before['mean']:g} → {after['mean']:g} "
        f"({change['mean']:+g} ± {change['sd'] or 0:g}{note})"
    )


def write_signal_report(
    path: Path, results: Mapping[str, Any], settings: SignalSettings
) -> None:
    names = {row["key"]: row["name"] for row in results["junctions"]}
    roads = {
        (junction["key"], row["approach"]): f"{row['name']}, from the {row['side']}"
        for junction in results["junctions"]
        for row in junction["approaches"]
    }
    lines = [
        "# Comparison of signal plans",
        "",
        "Simulated traffic. Real timings are unknown, and the results must not be used to set "
        "real signals.",
        "",
        f"Chosen on the tuning seeds: {results['tuning']['chosen']}. "
        f"Minutes of simulation: {results['minutes']}. "
        f"Average time of a run: {results['runs']['average_seconds']} s.",
        "",
    ]
    for case in settings.cases:
        lines += [f"## {case.label}", "", case.description, ""]
        plan_rows = []
        for junction, plans in results["plans"][case.key].items():
            for plan, timing in plans.items():
                greens = results["greens"][case.key][junction][plan]["phases"]
                limits = [
                    f"{a}-{b}"
                    for a, b in zip(timing["shortest"], timing["longest"], strict=True)
                ]
                fixed = f"{list(timing['green'])}, cycle {timing['cycle']}"
                plan_rows.append(
                    (
                        names[junction],
                        plan,
                        fixed if timing["green"] else ", ".join(limits),
                        ", ".join(str(row["mean"]) for row in greens),
                    )
                )
        lines += write_table(
            ("Junction", "Plan", "Green by phase (s)", "Average green shown (s)"), plan_rows
        )
        rows = [row for row in results["comparisons"] if row["case"] == case.key]
        lines += write_table(
            ("Signals", "Plan", "Whole area", *(label for _, label in AREA_ROWS)),
            (
                (
                    row["scope"],
                    row["plan"],
                    VERDICTS[row["verdict"]],
                    *(describe(row["area"]["figures"][name]) for name, _ in AREA_ROWS),
                )
                for row in rows
            ),
        )
        lines += write_table(
            ("Junction", "Approach", "Plan", *(label for _, label in APPROACH_ROWS)),
            (
                (
                    names[approach["junction"]],
                    roads[approach["junction"], approach["approach"]],
                    row["plan"],
                    *(describe(approach[name]) for name, _ in APPROACH_ROWS),
                )
                for row in rows
                for approach in row["approaches"]
            ),
        )
    path.write_text("\n".join(lines), encoding="utf-8")
