import json
from typing import Any

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from data_pipeline import dataset
from data_pipeline.cleaning import FILL_LIMIT, Issue, Quality
from data_pipeline.config import Paths
from data_pipeline.detection import FLAT_LIMIT, MAX_SPEED_MPH
from data_pipeline.errors import PipelineError
from data_pipeline.storage.parquet import list_partitions

PERCENTILES = (1, 5, 10, 25, 50, 75, 90, 95, 99)
SPEED_BANDS = (0, 10, 20, 30, 40, 50, 60, 70, 80, int(MAX_SPEED_MPH))
CONGESTION_MPH = 40
SENSORS_LISTED = 10
COLUMNS = ["sensor_id", "time_utc", "speed_mph", "quality", "issue", "repeated_day"]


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


def build_report(paths: Paths) -> dict[str, Any]:
    try:
        findings = json.loads(paths.validation.read_text(encoding="utf-8"))
        splits = json.loads(paths.splits.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise PipelineError(
            "Results are missing. Run the validate and clean commands first."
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
        "repeated_day_readings": int(readings["repeated_day"].sum()),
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
gaps stay missing, and so do readings that continue a value unchanged for {FLAT_LIMIT}
readings.

{issues}

{report["repeated_day_readings"]:,} readings belong to days that copy an earlier day of
the same sensor. They keep their speed and are marked `repeated_day`.

{report["sensors_with_missing_readings"]} sensors have missing readings. The most
affected are:

{worst}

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
"""


def write_report(paths: Paths) -> dict[str, Any]:
    report = build_report(paths)
    paths.report_json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    paths.report_markdown.write_text(format_markdown(report), encoding="utf-8")
    return report
