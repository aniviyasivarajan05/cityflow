import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from data_pipeline.cleaning import CleanData, Issue, Quality
from data_pipeline.config import Paths
from data_pipeline.dataset import KMH_PER_MPH
from data_pipeline.errors import PipelineError
from data_pipeline.sources import RawData

if TYPE_CHECKING:
    from data_pipeline.analysis import Analysis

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
    shared_days: pd.DataFrame,
    paths: Paths,
) -> int:
    paths.processed.mkdir(parents=True, exist_ok=True)
    build_sensors(raw).to_parquet(paths.sensors, index=False)
    build_connections(raw).to_parquet(paths.connections, index=False)
    for path, table in (
        (paths.copied_days, data.copied_days),
        (paths.partial_copies, data.partial_copies),
        (paths.shared_days, shared_days),
    ):
        table.to_csv(path, index=False, lineterminator="\n")
    for path, content in ((paths.splits, splits), (paths.cleaning, review)):
        path.write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8")
    return write_readings(data, paths.readings)


def list_partitions(paths: Paths) -> list[Path]:
    files = sorted(paths.readings.glob("month=*/*.parquet"))
    if not files:
        raise PipelineError("There are no cleaned readings. Run the clean command first.")
    return files


@dataclass(frozen=True)
class Readings:
    """The cleaned readings with one row per time and one column per sensor."""

    index: pd.DatetimeIndex
    sensor_ids: list[str]
    speed: np.ndarray
    usable_target: np.ndarray
    duplicated: np.ndarray
    quality: dict[str, np.ndarray]


def decode(column: pa.ChunkedArray) -> tuple[np.ndarray, list[str]]:
    """Return the codes and names of a text column, which is far smaller than its text."""
    encoded = column.unify_dictionaries().combine_chunks()
    return encoded.indices.to_numpy(), encoded.dictionary.to_pylist()


def read_readings(paths: Paths) -> Readings:
    """Read the columns needed for the analysis. Rows are ordered by sensor and time."""
    columns = ["sensor_id", "time_utc", "speed_mph", "quality", "usable_target", "duplicated"]
    times: list[np.ndarray] = []
    parts: dict[str, list[np.ndarray]] = {name: [] for name in columns[2:]}
    sensor_ids: list[str] = []
    for file in list_partitions(paths):
        # Reading the file itself avoids the partition column that pandas would infer.
        with pq.ParquetFile(file) as parquet:
            table = parquet.read(columns=columns)
        codes, names = decode(table["sensor_id"])
        count = int((codes == codes[0]).sum())
        order = codes[::count]
        ids = [names[code] for code in order]
        time = table["time_utc"].to_numpy()
        in_order = (
            len(codes) == count * len(ids)
            and (codes == np.repeat(order, count)).all()
            and (time == np.tile(time[:count], len(ids))).all()
        )
        if not in_order or (sensor_ids and ids != sensor_ids):
            raise PipelineError(f"{file} is not ordered by sensor and time")
        sensor_ids = ids
        times.append(time[:count])
        qualities, names = decode(table["quality"])
        # Quality is a number, so its names are looked up once and not per reading.
        numbers = np.array([Quality[name] for name in names])[qualities]
        for name, blocks in parts.items():
            values = numbers if name == "quality" else table[name].to_numpy()
            blocks.append(values.reshape(len(ids), count).T)
    quality = np.concatenate(parts["quality"])
    return Readings(
        index=pd.DatetimeIndex(np.concatenate(times), tz="UTC"),
        sensor_ids=sensor_ids,
        speed=np.concatenate(parts["speed_mph"]).astype(np.float64),
        usable_target=np.concatenate(parts["usable_target"]).astype(bool),
        duplicated=np.concatenate(parts["duplicated"]).astype(bool),
        quality={name.name: quality == name for name in Quality},
    )


def write_analysis(analysis: "Analysis", paths: Paths) -> None:
    paths.analysis.mkdir(parents=True, exist_ok=True)
    results = pd.DataFrame(
        [(name, json.dumps(value)) for name, value in analysis.results.items()],
        columns=["name", "value"],
    )
    for name, table in {
        "sensors": analysis.sensors,
        "hourly_speeds": analysis.hourly,
        "daily_sensor_speeds": analysis.daily.assign(
            local_date=analysis.daily["local_date"].dt.date
        ),
        "network_hours": analysis.network_hours.assign(
            local_date=analysis.network_hours["local_date"].dt.date
        ),
        "daily_speed_bins": analysis.speed_bins.assign(
            local_date=analysis.speed_bins["local_date"].dt.date
        ),
        "analysis_results": results,
    }.items():
        table.to_parquet(paths.analysis / f"{name}.parquet", index=False)
    paths.analysis_results.write_text(
        json.dumps(analysis.results, indent=2) + "\n", encoding="utf-8"
    )
