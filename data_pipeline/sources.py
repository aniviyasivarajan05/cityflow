"""Reads the raw files. Nothing here changes a value or writes to disk."""

import csv
import pickle
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from numpy._core.multiarray import _reconstruct

from data_pipeline.dataset import CONNECTIONS, SENSORS, SPEEDS
from data_pipeline.download import require_valid
from data_pipeline.errors import PipelineError

TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S"

# The file was written with an older NumPy, whose module name appears in the pickle.
ALLOWED_TYPES = {
    ("numpy.core.multiarray", "_reconstruct"): _reconstruct,
    ("numpy", "ndarray"): np.ndarray,
    ("numpy", "dtype"): np.dtype,
}


@dataclass(frozen=True)
class RawData:
    """`speeds` has local timestamps without a zone as its index."""

    speeds: pd.DataFrame
    sensors: pd.DataFrame
    connection_ids: list[str]
    connection_weights: np.ndarray


class RestrictedUnpickler(pickle.Unpickler):
    def find_class(self, module: str, name: str) -> Any:
        try:
            return ALLOWED_TYPES[(module, name)]
        except KeyError:
            raise PipelineError(
                f"The connection file refers to {module}.{name}, which is not allowed"
            ) from None


def read_connections(path: Path) -> tuple[list[str], np.ndarray]:
    with path.open("rb") as file:
        # latin1 is NumPy's documented encoding for arrays pickled by Python 2.
        content = RestrictedUnpickler(file, encoding="latin1").load()
    try:
        ids, positions, weights = content
        consistent = positions == {sensor: index for index, sensor in enumerate(ids)}
    except (TypeError, ValueError) as exc:
        raise PipelineError("The connection file has an unexpected layout") from exc
    if not consistent or not isinstance(weights, np.ndarray):
        raise PipelineError("The connection file has an inconsistent sensor order")
    return list(ids), weights.astype(np.float64)


def read_speeds(path: Path) -> pd.DataFrame:
    # pandas renames repeated headers, so they are checked before it reads the file.
    with path.open(newline="", encoding="utf-8") as file:
        header = next(csv.reader(file), [])
    ids = header[1:]
    if not ids or header[0] != "":
        raise PipelineError(f"{path.name} must start with an unnamed time column")
    if len(set(ids)) != len(ids):
        raise PipelineError(f"{path.name} contains the same sensor more than once")
    try:
        speeds = pd.read_csv(path, index_col=0, dtype=dict.fromkeys(ids, np.float64))
        speeds.index = pd.DatetimeIndex(
            pd.to_datetime(speeds.index, format=TIMESTAMP_FORMAT)
        ).as_unit("us")
    except ValueError as exc:
        raise PipelineError(f"{path.name} contains an unreadable value: {exc}") from exc
    return speeds


def read_sensors(path: Path) -> pd.DataFrame:
    try:
        return pd.read_csv(path, dtype={"sensor_id": str})
    except ValueError as exc:
        raise PipelineError(f"{path.name} cannot be read: {exc}") from exc


def read_raw(folder: Path) -> RawData:
    for file in (SPEEDS, SENSORS, CONNECTIONS):
        require_valid(folder / file.name, file)
    ids, weights = read_connections(folder / CONNECTIONS.name)
    return RawData(
        speeds=read_speeds(folder / SPEEDS.name),
        sensors=read_sensors(folder / SENSORS.name),
        connection_ids=ids,
        connection_weights=weights,
    )
