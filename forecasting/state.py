"""Keeps the results of finished steps, so that an interrupted run can continue."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any


def write_json(path: Path, content: Any) -> None:
    """Write through a temporary file, so a file that exists is always complete."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name("partial-" + path.name)
    temporary.write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def remember[T](path: Path, calculate: Callable[[], T]) -> T:
    """Return the stored result of a step, or calculate and store it."""
    if not path.exists():
        write_json(path, calculate())
    return read_json(path)
