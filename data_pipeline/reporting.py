import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from data_pipeline import dataset
from data_pipeline.cleaning import FILL_LIMIT, Issue, Quality
from data_pipeline.config import Paths
from data_pipeline.detection import COPY_SHARE, MAX_SPEED_MPH, PARTIAL_COPY_SHARE
from data_pipeline.errors import PipelineError
from data_pipeline.storage.parquet import list_partitions

PERCENTILES = (1, 5, 10, 25, 50, 75, 90, 95, 99)
SPEED_BANDS = (0, 10, 20, 30, 40, 50, 60, 70, 80, int(MAX_SPEED_MPH))
CONGESTION_MPH = 40
SENSORS_LISTED = 10
COLUMNS = [
    "sensor_id",
    "time_utc",
    "speed_mph",
    "quality",
    "issue",
    "duplicated",
    "usable_target",
    "usable_window",
]
# Parts of the local day for the flat readings, as first and last hour.
DAY_PARTS = {
    "00-06": (0, 6),
    "07-11": (7, 11),
    "12-16": (12, 16),
    "17-21": (17, 21),
    "22-23": (22, 23),
}


def read_readings(paths: Paths) -> pd.DataFrame:
    frames = []
    for file in list_partitions(paths):
        with pq.ParquetFile(file) as parquet:
            frames.append(parquet.read(columns=COLUMNS).to_pandas())
    return pd.concat(frames, ignore_index=True)


def percent(part: float, whole: float) -> float:
    return round(100 * part / whole, 3)


def summarise_quality(readings: pd.DataFrame) -> dict[str, Any]:
    counts = readings["quality"].value_counts()
    values = {quality.name: int(counts.get(quality.name, 0)) for quality in Quality}
    available = values["observed"] + values["filled"]
    return values | {
        "total": len(readings),
        "coverage_percent": percent(available, len(readings)),
    }


def summarise_speeds(speeds: pd.Series) -> dict[str, Any]:
    counts, _ = np.histogram(speeds, bins=SPEED_BANDS)
    return {
        "mean_mph": round(float(speeds.mean()), 2),
        "standard_deviation_mph": round(float(speeds.std()), 2),
        "min_mph": float(speeds.min()),
        "max_mph": float(speeds.max()),
        "percentiles_mph": {
            str(name): round(float(value), 1)
            for name, value in zip(
                PERCENTILES, np.percentile(speeds, PERCENTILES), strict=True
            )
        },
        "bands": [
            {
                "from_mph": low,
                "to_mph": high,
                "readings": int(count),
                "percent": percent(count, len(speeds)),
            }
            for low, high, count in zip(
                SPEED_BANDS[:-1], SPEED_BANDS[1:], counts, strict=True
            )
        ],
        "congested_percent": percent((speeds < CONGESTION_MPH).sum(), len(speeds)),
    }


def find_periods(day: pd.Timestamp, splits: dict[str, Any]) -> str:
    """Name the periods that a local day falls in. A boundary can lie within a day."""
    start = day.tz_localize(dataset.TIMEZONE)
    end = (day + pd.Timedelta(days=1)).tz_localize(dataset.TIMEZONE)
    return " and ".join(
        name
        for name, period in splits.items()
        if start <= pd.Timestamp(period["end_utc"])
        and end > pd.Timestamp(period["start_utc"])
    )


def summarise_copies(copies: pd.DataFrame, splits: dict[str, Any]) -> dict[str, Any]:
    periods = {
        day: find_periods(day, splits)
        for day in {*copies["copied_day"], *copies["source_day"]}
    }
    copies = copies.assign(
        split=copies["copied_day"].map(periods),
        source_split=copies["source_day"].map(periods),
    )
    pairs = copies.groupby(["copied_day", "source_day", "split", "source_split"])
    return {
        "sensor_days": len(copies),
        "sensors": int(copies["sensor_id"].nunique()),
        "days": int(copies["copied_day"].nunique()),
        "exact_matches": int((copies["match_percent"] == 100).sum()),
        "lowest_match_percent": float(copies["match_percent"].min())
        if len(copies)
        else None,
        "from_another_sensor": int(
            (copies["sensor_id"] != copies["source_sensor_id"]).sum()
        ),
        "sensor_days_by_split": {
            split: {
                "copied": len(rows),
                "source_in_train": int((rows["source_split"] == "train").sum()),
            }
            for split, rows in copies.groupby("split", sort=False)
        },
        "pairs": [
            {
                "copied_day": str(copied.date()),
                "source_day": str(source.date()),
                "split": split,
                "source_split": source_split,
                "sensors": sorted(rows["sensor_id"].astype(str)),
                "lowest_match_percent": float(rows["match_percent"].min()),
            }
            for (copied, source, split, source_split), rows in pairs
        ],
    }


def summarise_usability(rows: pd.DataFrame, rules: dict[str, Any]) -> dict[str, Any]:
    sensors = rows["sensor_id"].nunique()
    length = rules["input_readings"] + rules["horizon_readings"]
    windows = max(rows["time_utc"].nunique() - length + 1, 0) * sensors
    usable = rows.groupby("sensor_id", observed=True)["usable_window"].sum()
    return {
        "readings": len(rows),
        "duplicated": int(rows["duplicated"].sum()),
        "usable_targets": int(rows["usable_target"].sum()),
        "usable_targets_percent": percent(rows["usable_target"].sum(), len(rows)),
        "windows": windows,
        "usable_windows": int(usable.sum()),
        "usable_windows_percent": percent(usable.sum(), windows) if windows else 0.0,
        "sensors_without_usable_windows": int((usable == 0).sum()),
    }


def read_copies(path: Path) -> pd.DataFrame:
    return pd.read_csv(
        path,
        dtype={"sensor_id": str, "source_sensor_id": str},
        parse_dates=["copied_day", "source_day"],
    )


def build_report(paths: Paths) -> dict[str, Any]:
    try:
        findings = json.loads(paths.validation.read_text(encoding="utf-8"))
        splits = json.loads(paths.splits.read_text(encoding="utf-8"))
        cleaning = json.loads(paths.cleaning.read_text(encoding="utf-8"))
        copies = read_copies(paths.copied_days)
        partial = read_copies(paths.partial_copies)
        analysis = json.loads(paths.analysis_results.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise PipelineError(
            "Results are missing. Run the validate, clean and analyse commands first."
        ) from exc

    readings = read_readings(paths)
    issues = pd.crosstab(readings["issue"], readings["quality"])
    missing = readings["quality"] == Quality.missing.name
    per_sensor = missing.groupby(readings["sensor_id"], observed=True).mean()
    worst = per_sensor[per_sensor > 0].sort_values(ascending=False, kind="stable")
    for period in splits.values():
        rows = readings["time_utc"].between(
            pd.Timestamp(period["start_utc"]), pd.Timestamp(period["end_utc"])
        )
        period["quality"] = summarise_quality(readings[rows])
        period["usability"] = summarise_usability(readings[rows], cleaning["rules"])

    return {
        "dataset": {
            "title": dataset.TITLE,
            "label": dataset.LABEL,
            "region": dataset.REGION,
            "url": dataset.RECORD_URL,
            "doi": dataset.DOI,
            "licence": dataset.LICENCE,
            "files": [{"name": file.name, "md5": file.md5} for file in dataset.FILES],
        },
        "coverage": {
            "sensors": int(readings["sensor_id"].nunique()),
            "first_reading_utc": readings["time_utc"].min().isoformat(),
            "last_reading_utc": readings["time_utc"].max().isoformat(),
            "times": int(readings["time_utc"].nunique()),
        },
        "quality": summarise_quality(readings),
        "issues": {
            issue.name: {
                quality.name: int(issues.get(quality.name, {}).get(issue.name, 0))
                for quality in (Quality.filled, Quality.missing)
            }
            for issue in Issue
            if issue is not Issue.none
        },
        "rules": cleaning["rules"],
        "flat_readings": cleaning["flat_readings"],
        "copied_days": summarise_copies(copies, splits),
        "shared_days": cleaning["shared_days"],
        "partial_copies": [
            {
                "sensor_id": row.sensor_id,
                "day": str(row.copied_day.date()),
                "source_day": str(row.source_day.date()),
                "match_percent": row.match_percent,
                "flagged": bool(row.flagged),
            }
            for row in partial.itertuples()
        ],
        "analysis": analysis,
        "duplicated_readings": int(readings["duplicated"].sum()),
        "sensors_with_missing_readings": len(worst),
        "sensors_with_most_missing": [
            {"sensor_id": str(sensor), "missing_percent": round(100 * share, 2)}
            for sensor, share in worst.head(SENSORS_LISTED).items()
        ],
        "speeds": summarise_speeds(readings["speed_mph"].dropna()),
        "splits": splits,
        "validation": findings,
    }


def format_table(header: list[str], rows: list[list[Any]]) -> str:
    lines = [header, ["---"] * len(header), *rows]
    return "\n".join("| " + " | ".join(map(str, line)) + " |" for line in lines)


def to_kmh(mph: float) -> str:
    return f"{mph * dataset.KMH_PER_MPH:.1f}"


def format_flat_readings(report: dict[str, Any]) -> str:
    review, rules = report["flat_readings"], report["rules"]
    limits = format_table(
        [
            "Limit",
            "Over limit",
            "Steady night, kept",
            "Removed",
            "Sensors",
            "Median mph",
            "5% to 95% mph",
            "Neighbour readings changing",
        ],
        [
            [
                f"{limit['limit_hours']:g} h",
                f"{limit['readings_over_limit']:,}",
                f"{limit['steady_night_readings_kept']:,}",
                f"{limit['readings_removed']:,}",
                limit["sensors_affected"],
                limit.get("median_speed_mph", "-"),
                " to ".join(map(str, limit.get("speed_range_mph", ["-"]))),
                f"{limit.get('neighbours_changing_percent', '-')}%",
            ]
            for limit in review["limits"]
        ],
    )
    hours = format_table(
        ["Limit", *(f"{part} h" for part in DAY_PARTS)],
        [
            [
                f"{limit['limit_hours']:g} h",
                *(
                    f"{sum(limit['removed_by_local_hour'][first : last + 1]):,}"
                    for first, last in DAY_PARTS.values()
                ),
            ]
            for limit in review["limits"]
        ],
    )
    runs = format_table(
        [
            "Unchanged period",
            "Count",
            "Sensors",
            "Median length",
            "Neighbours moved by",
            "Off usual speed by",
            "Sensor usually repeats",
            "Same start and end as another sensor",
        ],
        [
            [
                name.capitalize(),
                f"{group['runs']:,}",
                group["sensors"],
                f"{group['median_hours']} h",
                f"{group['neighbour_movement_mph']} mph",
                f"{group['difference_from_usual_mph']} mph",
                f"{group['usual_repeat_percent']}%",
                f"{group['same_span_as_other_sensor_percent']}%",
            ]
            for name, group in review["runs_over_limit"].items()
            if group["runs"]
        ],
    )
    return f"""## Flat readings

The limit is {rules["flat_limit_hours"]:g} h. Free-flowing traffic that stays unchanged
within one night ({rules["night_start_hour"]}:00 to {rules["night_end_hour"]}:00 local
time) is kept.

{limits}

Across all readings, {review["usual_neighbours_changing_percent"]}% of neighbouring
readings change from one to the next.

Removed readings by local time of day:

{hours}

Unchanged periods longer than {rules["flat_limit_hours"]:g} h:

{runs}

{review["kept_before_a_flat_day"]:,} of the kept night readings belong to periods that
continue into the day, so some of them may already be faulty."""


def format_shared_days(report: dict[str, Any]) -> str:
    shared = report["shared_days"]
    if not shared["sensor_days"]:
        return ""

    def show(value: float | None, unit: str) -> str:
        return "-" if value is None else f"{value}{unit}"

    relations = format_table(
        [
            "Sensors",
            "Pairs",
            "Nearest",
            "Median distance",
            "Farthest",
            "Equal readings on other days",
            "Highest",
        ],
        [
            [
                row["relation"].capitalize(),
                row["pairs"],
                show(row["nearest_km"], " km"),
                show(row["median_km"], " km"),
                show(row["farthest_km"], " km"),
                show(row["usual_match_percent"], "%"),
                show(row["highest_usual_match_percent"], "%"),
            ]
            for row in shared["relations"]
        ],
    )
    return f"""### Different sensors with the same day

{shared["sensor_days"]} of the copies are days on which {shared["sensors"]} sensors report
exactly the same readings as another sensor at the same time, from {shared["days"][0]} to
{shared["days"][-1]}. They form {shared["pairs"]} pairs:

{relations}

On other days the same pairs rarely agree, even where sensors are next to each other. An
identical day is therefore not plausible as traffic, and every sensor of a pair is flagged.
{shared["pairs_without_comparison"]} pairs have too few other days to compare.
`shared-days.csv` lists the pairs."""


def format_partial_copies(report: dict[str, Any]) -> str:
    partial = report["partial_copies"]
    if not partial:
        return ""
    table = format_table(
        ["Sensor", "Day", "Matches", "Match", "Flagged"],
        [
            [
                row["sensor_id"],
                row["day"],
                row["source_day"],
                f"{row['match_percent']}%",
                "Yes" if row["flagged"] else "No",
            ]
            for row in partial
        ],
    )
    return f"""### Partial copies

Warning: {len(partial)} sensor-days match an earlier day in {PARTIAL_COPY_SHARE:.0%} to
{COPY_SHARE:.0%} of their readings. They stay in the analysis unless they are flagged for
copying another sensor exactly.

{table}"""


def format_analysis(report: dict[str, Any]) -> str:
    analysis = report["analysis"]
    if not analysis:
        return ""
    method, readings = analysis["method"], analysis["readings"]

    def show(share: float | None) -> str:
        return "-" if share is None else f"{100 * share:.2f}%"

    thresholds = format_table(
        ["Threshold", "All readings", "Low-traffic hours", "Weekday peaks"],
        [
            [
                f"{100 * row['ratio']:.0f}%",
                show(row["all"]),
                show(row["low_traffic_hours"]),
                show(row["weekday_peaks"]),
            ]
            for row in analysis["ratios"]["thresholds"]
        ],
    )
    distribution = format_table(
        ["Speed ratio", "Weekday peak readings"],
        [
            [
                f"{100 * row['from_ratio']:.0f}% to {100 * row['from_ratio'] + 5:.0f}%",
                show(row["share"]),
            ]
            for row in analysis["ratios"]["weekday_peak_distribution"]
        ],
    )
    sections = [
        f"""## Traffic patterns

{readings["analysed"]:,} of {readings["total"]:,} readings are analysed. Filled, missing and
duplicated readings are left out, and so are {readings["sensors_without_free_flow"]} sensors
with fewer than {method["free_flow_min_nights"]} usable nights.

Traffic counts as congested below {100 * method["congestion_ratio"]:.0f}% of the free-flow
speed. Share of congested readings for other thresholds:

{thresholds}

Weekday peaks are 07:00 to 10:00 and 15:00 to 19:00:

{distribution}"""
    ]
    if groups := analysis["weekday_weekend"]:
        speed, rate = groups["speed_kmh"], groups["congestion_rate"]
        sections.append(
            format_table(
                ["", "Weekdays", "Weekends", "Difference", "95% confidence interval"],
                [
                    [
                        "Average speed (km/h)",
                        *(f"{speed[k]:.1f}" for k in ("weekday", "weekend", "difference")),
                        f"{speed['interval'][0]:.1f} to {speed['interval'][1]:.1f}",
                    ],
                    [
                        "Congestion rate (% and points)",
                        *(
                            f"{100 * rate[k]:.1f}"
                            for k in ("weekday", "weekend", "difference")
                        ),
                        f"{100 * rate['interval'][0]:.1f} to "
                        f"{100 * rate['interval'][1]:.1f}",
                    ],
                ],
            )
        )
    if trend := analysis["trend"]:
        low, high = trend["interval"]
        sections.append(
            f"Trend: {trend['change_per_30_days']:.2f} km/h per 30 days, 95% confidence "
            f"interval {low:.2f} to {high:.2f}."
        )
    if seasonality := analysis["seasonality"]:
        sections.append(
            f"Strength of the daily pattern: {seasonality['daily_strength']:.2f}. Strength "
            f"of the weekly pattern: {seasonality['weekly_strength']:.2f}. 1 is perfectly "
            "regular."
        )
    if analysis["autocorrelation"]:
        sections.append(
            format_table(
                ["Lag", "Autocorrelation, network", "Median sensor"],
                [
                    [
                        f"{row['lag_hours']} h",
                        *(
                            "-" if row[k] is None else f"{row[k]:.2f}"
                            for k in ("network", "median_sensor")
                        ),
                    ]
                    for row in analysis["autocorrelation"]
                ],
            )
        )
    return "\n\n".join(sections)


def format_usability(report: dict[str, Any]) -> str:
    rules = report["rules"]
    table = format_table(
        [
            "Period",
            "Readings",
            "Duplicated",
            "Usable targets",
            "Usable windows",
            "Sensors without usable windows",
        ],
        [
            [
                name.capitalize(),
                f"{use['readings']:,}",
                f"{use['duplicated']:,}",
                f"{use['usable_targets']:,} ({use['usable_targets_percent']}%)",
                f"{use['usable_windows']:,} ({use['usable_windows_percent']}%)",
                use["sensors_without_usable_windows"],
            ]
            for name, use in (
                (name, period["usability"]) for name, period in report["splits"].items()
            )
        ],
    )
    return f"""## Usable data

A window has {rules["input_readings"]} input and {rules["horizon_readings"]} target
readings of one sensor and lies in one period. It is usable if no input is duplicated and
every target is observed and not duplicated.

{table}"""


def format_copies(report: dict[str, Any]) -> tuple[str, str]:
    copies = report["copied_days"]
    if not copies["sensor_days"]:
        return "## Copied days\n\nNo copied days were found.", ""
    by_split = format_table(
        ["Period of the copy", "Sensor-days", "Source day in training"],
        [
            [name.capitalize(), f"{n['copied']:,}", f"{n['source_in_train']:,}"]
            for name, n in copies["sensor_days_by_split"].items()
        ],
    )
    pairs = format_table(
        ["Copied day", "Source day", "Sensors", "Lowest match", "Period", "Source period"],
        [
            [
                pair["copied_day"],
                pair["source_day"],
                len(pair["sensors"]),
                f"{pair['lowest_match_percent']}%",
                pair["split"].capitalize(),
                pair["source_split"].capitalize(),
            ]
            for pair in copies["pairs"]
        ],
    )
    summary = f"""## Copied days

{copies["sensor_days"]:,} sensor-days on {copies["days"]} different days copy another
day or sensor, at {copies["sensors"]} sensors. {copies["exact_matches"]:,} match exactly. The others
match in at least {copies["lowest_match_percent"]}% of their readings; the limit is
{COPY_SHARE:.0%}. {copies["from_another_sensor"]} copy a different sensor. Copies
keep their speeds and are marked `duplicated`.

{by_split}

The last section lists every pair of days. `copied-days.csv` also names the sensors."""
    return summary, f"\n## List of copied days\n\n{pairs}\n"


def format_markdown(report: dict[str, Any]) -> str:
    source, coverage = report["dataset"], report["coverage"]
    quality, speeds = report["quality"], report["speeds"]
    total = quality["total"]
    validation = format_table(
        ["Check", "Result", "Finding"],
        [[f["check"], f["level"], f["message"]] for f in report["validation"]],
    )
    outcome = format_table(
        ["Reading", "Count", "Share"],
        [
            [name.capitalize(), f"{quality[name]:,}", f"{percent(quality[name], total)}%"]
            for name in ("observed", "filled", "missing")
        ],
    )
    issues = format_table(
        ["Problem in the source", "Filled", "Left missing"],
        [
            [name.replace("_", " ").capitalize(), f"{n['filled']:,}", f"{n['missing']:,}"]
            for name, n in report["issues"].items()
        ],
    )
    worst = format_table(
        ["Sensor", "Missing"],
        [
            [sensor["sensor_id"], f"{sensor['missing_percent']}%"]
            for sensor in report["sensors_with_most_missing"]
        ],
    )
    percentiles = format_table(
        ["Percentile", "mph", "km/h"],
        [[p, mph, to_kmh(mph)] for p, mph in speeds["percentiles_mph"].items()],
    )
    bands = format_table(
        ["Speed (mph)", "Readings", "Share"],
        [
            [f"{b['from_mph']} to {b['to_mph']}", f"{b['readings']:,}", f"{b['percent']}%"]
            for b in speeds["bands"]
        ],
    )
    splits = format_table(
        ["Period", "First reading (UTC)", "Last reading (UTC)", "Times", "Coverage"],
        [
            [
                name.capitalize(),
                period["start_utc"],
                period["end_utc"],
                f"{period['readings_per_sensor']:,}",
                f"{period['quality']['coverage_percent']}%",
            ]
            for name, period in report["splits"].items()
        ],
    )
    copies, copied_pairs = format_copies(report)
    limit = report["rules"]["flat_limit_hours"]
    details = [copies, format_shared_days(report), format_partial_copies(report)]
    copy_sections = "\n\n".join(section for section in details if section)
    return f"""# {source["title"]} data quality report

{source["label"].capitalize()} freeway speeds from the {source["region"]}.
Source: [{source["doi"]}]({source["url"]}), {source["licence"]}.

## Coverage

{coverage["sensors"]} sensors and {coverage["times"]:,} times from
{coverage["first_reading_utc"]} to {coverage["last_reading_utc"]}, which makes
{total:,} readings. After cleaning, {quality["coverage_percent"]}% have a speed.

{outcome}

## Problems and treatment

Gaps of up to {FILL_LIMIT} readings are filled with the last accepted reading. Longer
gaps stay missing, and so do readings that continue a value unchanged for {limit:g} h,
except steady night traffic.

{issues}

{report["sensors_with_missing_readings"]} sensors have missing readings. The most
affected are:

{worst}

{copy_sections}

{format_flat_readings(report)}

{format_usability(report)}

{format_analysis(report)}

## Validation

{validation}

## Speeds after cleaning

Mean {speeds["mean_mph"]} mph ({to_kmh(speeds["mean_mph"])} km/h), standard deviation
{speeds["standard_deviation_mph"]} mph, range {speeds["min_mph"]} to {speeds["max_mph"]}
mph. {speeds["congested_percent"]}% of the readings are below {CONGESTION_MPH} mph and are
kept as genuine congestion.

{percentiles}

{bands}

## Periods for training, validation and testing

{splits}
{copied_pairs}"""


def write_report(paths: Paths) -> dict[str, Any]:
    report = build_report(paths)
    paths.report_json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    paths.report_markdown.write_text(format_markdown(report), encoding="utf-8")
    return report
