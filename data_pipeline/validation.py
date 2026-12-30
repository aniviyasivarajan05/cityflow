import json
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pandas as pd

from data_pipeline import detection
from data_pipeline.config import Rules
from data_pipeline.dataset import (
    EXPECTED_READINGS,
    EXPECTED_SENSORS,
    INTERVAL_MINUTES,
    KMH_PER_MPH,
    READINGS_PER_DAY,
    READINGS_PER_HOUR,
)
from data_pipeline.errors import PipelineError
from data_pipeline.sources import RawData
from data_pipeline.timezones import to_utc

SENSOR_COLUMNS = {
    "sensor_id",
    "Fwy",
    "Dir",
    "Abs_PM",
    "Latitude",
    "Longitude",
    "Length",
    "Type",
    "Lanes",
    "Name",
}
DAYLIGHT_SAVING_DAY = pd.Timestamp("2017-03-12")
INTERVAL = pd.Timedelta(minutes=INTERVAL_MINUTES)

NIGHT_HOURS = range(1, 5)
SUDDEN_CHANGE_MPH = 40

Level = Literal["ok", "warning", "critical"]


@dataclass(frozen=True)
class Finding:
    check: str
    level: Level
    message: str
    details: dict[str, Any] = field(default_factory=dict)


def check_shape(raw: RawData) -> Iterator[Finding]:
    readings, sensors = raw.speeds.shape
    if not readings:
        yield Finding("shape", "critical", "The speed file has no readings")
        return
    expected = (readings, sensors) == (EXPECTED_READINGS, EXPECTED_SENSORS)
    yield Finding(
        "shape",
        "ok" if expected else "warning",
        f"{sensors} sensors and {readings:,} readings per sensor "
        f"(expected {EXPECTED_SENSORS} and {EXPECTED_READINGS:,})",
        {"sensors": sensors, "readings": readings},
    )


def check_sensors(raw: RawData) -> Iterator[Finding]:
    missing_columns = SENSOR_COLUMNS - set(raw.sensors.columns)
    if missing_columns:
        yield Finding(
            "sensor columns",
            "critical",
            f"The sensor file lacks the columns {sorted(missing_columns)}",
        )
        return

    ids = raw.sensors["sensor_id"]
    if ids.duplicated().any():
        yield Finding("sensor ids", "critical", "The sensor file repeats a sensor")
    speeds, sensors = set(raw.speeds.columns), set(ids)
    connections = set(raw.connection_ids)
    if not speeds == sensors == connections:
        shared = speeds & sensors & connections
        yield Finding(
            "sensor ids",
            "critical",
            "The three files describe different sensors: "
            f"{sorted((speeds | sensors | connections) - shared)[:10]}",
        )
    else:
        yield Finding(
            "sensor ids", "ok", f"All three files describe the same {len(speeds)} sensors"
        )

    located = raw.sensors["Latitude"].between(-90, 90) & raw.sensors[
        "Longitude"
    ].between(-180, 180)
    if not located.all():
        yield Finding("sensor locations", "critical", "A sensor has no valid location")


def check_connections(raw: RawData) -> Iterator[Finding]:
    weights, count = raw.connection_weights, len(raw.connection_ids)
    if weights.shape != (count, count):
        yield Finding(
            "connections", "critical", f"The matrix has the shape {weights.shape}"
        )
        return
    if not ((weights >= 0) & (weights <= 1)).all():
        yield Finding("connections", "critical", "A weight lies outside 0 to 1")
        return
    links = int(np.count_nonzero(weights) - np.count_nonzero(np.diag(weights)))
    yield Finding(
        "connections",
        "ok",
        f"{links:,} directed connections between different sensors",
        {"connections": links, "symmetric": bool(np.array_equal(weights, weights.T))},
    )


def check_times(raw: RawData) -> Iterator[Finding]:
    local = pd.DatetimeIndex(raw.speeds.index)
    if local.duplicated().any():
        repeated = local[local.duplicated()][0]
        yield Finding("timestamps", "critical", f"{repeated} occurs more than once")
        return
    if not local.is_monotonic_increasing:
        yield Finding(
            "timestamp order", "warning", "Timestamps are not in order and are sorted"
        )
        local = local.sort_values()
    if (local != local.floor(INTERVAL)).any():
        yield Finding(
            "timestamps",
            "critical",
            f"A timestamp is not on a {INTERVAL_MINUTES}-minute mark",
        )
        return
    try:
        utc = to_utc(local)
    except PipelineError as exc:
        yield Finding("time zone", "critical", str(exc))
        return

    steps = utc[1:] - utc[:-1]
    gaps = steps[steps > INTERVAL]
    missing = int(sum(gap // INTERVAL - 1 for gap in gaps))
    yield Finding(
        "gaps",
        "warning" if missing else "ok",
        f"{missing:,} readings are absent from the UTC timeline",
        {
            "gaps": len(gaps),
            "missing_times": missing,
            "start_utc": utc[0].isoformat(),
            "end_utc": utc[-1].isoformat(),
        },
    )
    yield from check_daylight_saving(local, utc)


def check_daylight_saving(
    local: pd.DatetimeIndex, utc: pd.DatetimeIndex
) -> Iterator[Finding]:
    """On 12 March 2017 clocks went from 01:59 to 03:00, so the day has 23 hours."""
    on_day = local.normalize() == DAYLIGHT_SAVING_DAY
    if not on_day.any():
        return
    count = int(on_day.sum())
    steps = utc[on_day][1:] - utc[on_day][:-1]
    continuous = bool((steps == INTERVAL).all())
    complete = count == READINGS_PER_DAY - READINGS_PER_HOUR
    yield Finding(
        "daylight saving",
        "ok" if complete and continuous else "warning",
        f"12 March 2017 has {count} readings, none between 02:00 and 03:00, and is "
        f"{'continuous' if continuous else 'interrupted'} in UTC",
        {"readings": count, "continuous_in_utc": continuous},
    )


def check_unit(raw: RawData) -> Iterator[Finding]:
    night = pd.DatetimeIndex(raw.speeds.index).hour.isin(NIGHT_HOURS)
    values = raw.speeds.to_numpy()[night]
    values = values[values > 0]
    if not len(values):
        yield Finding("speed unit", "warning", "There are no night readings to test")
        return
    median = float(np.median(values))
    low, high = detection.FREE_FLOW_RANGE_MPH
    plausible = low <= median <= high
    yield Finding(
        "speed unit",
        "ok" if plausible else "critical",
        f"The median night speed is {median:.1f}. As mph this is "
        f"{'' if plausible else 'not '}normal free flow on a 65 mph freeway; as km/h "
        f"it would be only {median / KMH_PER_MPH:.0f} mph",
        {"night_median": median, "unit": "mph" if plausible else "unknown"},
    )


def check_values(raw: RawData, rules: Rules) -> Iterator[Finding]:
    speeds = raw.speeds.sort_index()
    values, ids = speeds.to_numpy(), speeds.columns
    local = pd.DatetimeIndex(speeds.index)

    def count(check: str, mask: np.ndarray, text: str, **details: Any) -> Finding:
        total = int(mask.sum())
        return Finding(
            check,
            "warning" if total else "ok",
            f"{total:,} {text}",
            {"count": total, "sensors": int(mask.any(axis=0).sum()), **details},
        )

    yield count("missing values", np.isnan(values), "readings are empty")
    zero = values == 0
    yield count(
        "zeros",
        zero,
        f"readings are zero, at {int(zero.any(axis=1).sum())} different times",
        times_local=[str(time) for time in local[zero.any(axis=1)][:20]],
    )
    yield count(
        "impossible speeds",
        detection.find_out_of_range(values),
        f"readings are below 0 or above {detection.MAX_SPEED_MPH:.0f} mph",
        highest_mph=float(np.nanmax(values)),
    )
    flat = detection.find_flat(values, local.hour.to_numpy(), rules)
    yield count(
        "flat readings",
        flat,
        f"readings continue a value unchanged for {rules.flat_limit_hours:g} h, not "
        "counting steady night traffic",
        longest_run_readings=int(detection.get_run_positions(values).max()),
    )
    change = np.abs(np.diff(values, axis=0)) > SUDDEN_CHANGE_MPH
    yield count(
        "sudden changes",
        change,
        f"readings differ by more than {SUDDEN_CHANGE_MPH} mph from the previous one; "
        "they are kept",
    )

    copies, partial = detection.find_copied_days(values, local, list(ids))
    per_sensor = copies["sensor_id"].value_counts() / local.normalize().nunique()
    mostly_copied = sorted(per_sensor.index[per_sensor > 0.9])
    yield Finding(
        "copied days",
        "warning" if len(copies) else "ok",
        f"{len(copies):,} sensor-days copy another day or sensor; "
        f"{len(mostly_copied)} sensors consist of little else",
        {
            "sensor_days": len(copies),
            "sensors": len(per_sensor),
            "mostly_copied_sensors": mostly_copied,
        },
    )
    shared = copies[copies["copied_day"] == copies["source_day"]]
    yield Finding(
        "shared days",
        "warning" if len(shared) else "ok",
        f"{len(shared):,} of these sensor-days equal another sensor on the same day",
        {"sensor_days": len(shared), "sensors": int(shared["sensor_id"].nunique())},
    )
    yield Finding(
        "partial copies",
        "warning" if len(partial) else "ok",
        f"{len(partial)} sensor-days match an earlier day in "
        f"{detection.PARTIAL_COPY_SHARE:.0%} to {detection.COPY_SHARE:.0%} of their "
        f"readings; {int(partial['flagged'].sum())} of them are flagged, because they "
        "copy another sensor exactly",
        {
            "sensor_days": len(partial),
            "flagged": int(partial["flagged"].sum()),
            "sensors": sorted(set(partial["sensor_id"])),
        },
    )
    frozen = detection.find_network_repeats(values)
    yield Finding(
        "network repeats",
        "warning" if frozen.any() else "ok",
        f"At {int(frozen.sum())} times at least "
        f"{detection.NETWORK_REPEAT_SHARE:.0%} of the sensors repeat their last reading",
        {"times_local": [str(time) for time in local[frozen][:20]]},
    )


def validate(raw: RawData, rules: Rules) -> list[Finding]:
    """Run every check, then raise if any problem makes the data unusable."""
    findings = [
        *check_shape(raw),
        *check_sensors(raw),
        *check_connections(raw),
        *check_times(raw),
    ]
    raise_if_critical(findings)
    findings += [*check_unit(raw), *check_values(raw, rules)]
    raise_if_critical(findings)
    return findings


def raise_if_critical(findings: list[Finding]) -> None:
    critical = [
        f"- {finding.check}: {finding.message}"
        for finding in findings
        if finding.level == "critical"
    ]
    if critical:
        raise PipelineError("The data failed validation:\n" + "\n".join(critical))


def write_findings(findings: list[Finding], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = [asdict(finding) for finding in findings]
    path.write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8")
