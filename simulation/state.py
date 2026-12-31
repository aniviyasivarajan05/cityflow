import json
from pathlib import Path
from typing import Any

from simulation.errors import SimulationError


def write_json(path: Path, content: Any) -> None:
    """Write through a temporary file, so a file that exists is always complete."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name("partial-" + path.name)
    temporary.write_text(
        json.dumps(content, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise SimulationError(f"{path} is missing. Run the earlier stages first") from None
