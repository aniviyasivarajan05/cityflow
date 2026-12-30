import os
import pickle
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from data_pipeline.errors import PipelineError
from data_pipeline.sources import read_connections, read_speeds


def write_pickle(path: Path, content: Any) -> Path:
    # The published file uses the module name of older NumPy versions.
    data = pickle.dumps(content, protocol=3)
    path.write_bytes(data.replace(b"numpy._core.multiarray", b"numpy.core.multiarray"))
    return path


def test_connections_are_read(tmp_path: Path) -> None:
    weights = np.array([[1, 0.5], [0, 1]], dtype=np.float32)
    path = write_pickle(tmp_path / "a.pkl", [["1", "2"], {"1": 0, "2": 1}, weights])

    ids, result = read_connections(path)

    assert ids == ["1", "2"]
    assert result.tolist() == [[1, 0.5], [0, 1]]


class Harmful:
    def __reduce__(self) -> tuple[Any, ...]:
        return os.mkdir, ("created-by-pickle",)


def test_other_types_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    path = write_pickle(tmp_path / "a.pkl", [["1"], {"1": 0}, Harmful()])

    with pytest.raises(PipelineError, match="not allowed"):
        read_connections(path)
    assert not Path("created-by-pickle").exists()


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (",1,1\n2017-01-01 00:00:00,60,61\n", "more than once"),
        (",1\n2017-01-01 00:00:00,fast\n", "unreadable"),
        (",1\n01/02/2017,60\n", "unreadable"),
        ("time,1\n2017-01-01 00:00:00,60\n", "unnamed time column"),
    ],
)
def test_unusable_speed_files_are_refused(
    tmp_path: Path, text: str, message: str
) -> None:
    path = tmp_path / "speeds.csv"
    path.write_text(text)

    with pytest.raises(PipelineError, match=message):
        read_speeds(path)
