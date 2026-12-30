import json
import shutil
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from data_pipeline.cleaning import CleanData, Issue, Quality
from data_pipeline.config import Paths
from data_pipeline.dataset import KMH_PER_MPH
from data_pipeline.errors import PipelineError
from data_pipeline.sources import RawData

SENSOR_NAMES = {
    "sensor_id": "sensor_id",
    "Name": "name",
    "Fwy": "freeway",
    "Dir": "direction",
    "Type": "lane_type",
    "Lanes": "lanes",
    "Length": "length_miles",
    "Abs_PM": "absolute_postmile",
    "Latitude": "latitude",
    "Longitude": "longitude",
}


def to_dictionary(codes: np.ndarray, names: list[str]) -> pa.DictionaryArray:
    return pa.DictionaryArray.from_arrays(pa.array(codes), pa.array(names))


def build_table(data: CleanData, rows: np.ndarray) -> pa.Table:
    """Arrange the given times as one row per sensor and time, ordered by sensor."""
    sensors = len(data.sensor_ids)

    def flatten(values: np.ndarray) -> np.ndarray:
        return values[rows].T.ravel()

    speed = flatten(data.speed)
    return pa.table(
        {
            "sensor_id": to_dictionary(
                np.repeat(np.arange(sensors, dtype=np.int16), len(rows)),
                data.sensor_ids,
            ),
            "time_utc": pa.array(
                np.tile(data.index[rows].tz_localize(None).to_numpy(), sensors),
                type=pa.timestamp("us"),
            ).cast(pa.timestamp("us", tz="UTC")),
            "source_speed_mph": pa.array(flatten(data.source), from_pandas=True),
            "speed_mph": pa.array(speed, from_pandas=True),
            "speed_kmh": pa.array(np.round(speed * KMH_PER_MPH, 2), from_pandas=True),
            "quality": to_dictionary(
                flatten(data.quality), [quality.name for quality in Quality]
            ),
            "issue": to_dictionary(
                flatten(data.issue), [issue.name for issue in Issue]
            ),
            "duplicated": pa.array(flatten(data.duplicated)),
            "usable_target": pa.array(flatten(data.usable_target)),
            "usable_window": pa.array(flatten(data.usable_window)),
        }
    )


def write_readings(data: CleanData, folder: Path) -> int:
    """Replace the folder with one partition per UTC month and return the row count."""
    temporary = folder.with_name(folder.name + ".tmp")
    shutil.rmtree(temporary, ignore_errors=True)
    months = data.index.strftime("%Y-%m")
    total = 0
    for month in months.unique():
        table = build_table(data, np.flatnonzero(months == month))
        partition = temporary / f"month={month}"
        partition.mkdir(parents=True)
        pq.write_table(table, partition / "part-0.parquet", compression="zstd")
        total += table.num_rows
    # The previous version is only removed once the new one is complete.
    if folder.exists():
        shutil.rmtree(folder)
    temporary.rename(folder)
    return total


def build_sensors(raw: RawData) -> pd.DataFrame:
    sensors = raw.sensors[list(SENSOR_NAMES)].rename(columns=SENSOR_NAMES)
    return sensors.sort_values("sensor_id", ignore_index=True)


def build_connections(raw: RawData) -> pd.DataFrame:
    """List the non-zero weights between different sensors."""
    weights = raw.connection_weights.copy()
    np.fill_diagonal(weights, 0)
    origins, destinations = np.nonzero(weights)
    ids = np.array(raw.connection_ids)
    connections = pd.DataFrame(
        {
            "from_sensor_id": ids[origins],
            "to_sensor_id": ids[destinations],
            "weight": weights[origins, destinations],
        }
    )
    return connections.sort_values(
        ["from_sensor_id", "to_sensor_id"], ignore_index=True
    )


def write_dataset(
    raw: RawData,
    data: CleanData,
    splits: dict[str, dict[str, str | int]],
    review: dict[str, Any],
    paths: Paths,
) -> int:
    paths.processed.mkdir(parents=True, exist_ok=True)
    build_sensors(raw).to_parquet(paths.sensors, index=False)
    build_connections(raw).to_parquet(paths.connections, index=False)
    data.copied_days.to_csv(paths.copied_days, index=False, lineterminator="\n")
    for path, content in ((paths.splits, splits), (paths.cleaning, review)):
        path.write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8")
    return write_readings(data, paths.readings)


def list_partitions(paths: Paths) -> list[Path]:
    files = sorted(paths.readings.glob("month=*/*.parquet"))
    if not files:
        raise PipelineError("There are no cleaned readings. Run the clean command first.")
    return files


def aggregate_hours(file: Path) -> pa.Table:
    """Summarise a partition by sensor and hour, given in UTC without a zone.

    Missing readings only count as missing and do not affect the speeds.
    """
    # Reading the file itself avoids the partition column that pandas would infer.
    with pq.ParquetFile(file) as parquet:
        table = parquet.read(
            columns=["sensor_id", "time_utc", "speed_mph", "quality", "duplicated"]
        )
    quality = table["quality"].cast(pa.string())
    # PyArrow rounds and prints times with a zone very slowly, so UTC is left implicit.
    time = table["time_utc"].cast(pa.timestamp("us"))
    columns = {
        "sensor_id": table["sensor_id"].cast(pa.string()),
        "hour_start": pc.floor_temporal(time, unit="hour"),
        "speed_mph": table["speed_mph"],
        "duplicated": table["duplicated"].cast(pa.int16()),
    }
    for name in Quality:
        columns[name.name] = pc.equal(quality, name.name).cast(pa.int16())
    hours = (
        pa.table(columns)
        .group_by(["sensor_id", "hour_start"])
        .aggregate(
            [
                ("speed_mph", "mean"),
                ("speed_mph", "min"),
                ("speed_mph", "max"),
                *((name.name, "sum") for name in Quality),
                ("duplicated", "sum"),
            ]
        )
    )
    mean = hours["speed_mph_mean"]
    return pa.table(
        {
            "sensor_id": hours["sensor_id"],
            "hour_start": hours["hour_start"],
            "mean_speed_mph": pc.round(mean, 2),
            "mean_speed_kmh": pc.round(pc.multiply(mean, KMH_PER_MPH), 2),
            "min_speed_mph": hours["speed_mph_min"],
            "max_speed_mph": hours["speed_mph_max"],
            "observed_readings": hours["observed_sum"],
            "filled_readings": hours["filled_sum"],
            "missing_readings": hours["missing_sum"],
            "duplicated_readings": hours["duplicated_sum"],
        }
    )
