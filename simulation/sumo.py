"""Starts the SUMO programs of the installed Python package."""

import logging
import os
import subprocess
import time
from collections.abc import Sequence
from pathlib import Path

import sumo

from simulation.errors import SimulationError

logger = logging.getLogger(__name__)


def run_program(
    name: str, arguments: Sequence[str | Path], log: Path, timeout: float | None = None
) -> float:
    """Run a program, keep its messages in `log` and return the seconds it took."""
    program = Path(sumo.SUMO_HOME) / "bin" / name
    log.parent.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    # The variable applies to this process only. System settings stay as they are.
    environment = os.environ | {"SUMO_HOME": str(sumo.SUMO_HOME)}
    with log.open("w", encoding="utf-8") as output:
        try:
            result = subprocess.run(
                [str(program), *map(str, arguments)],
                stdout=output,
                stderr=subprocess.STDOUT,
                env=environment,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise SimulationError(f"{name} took longer than {timeout:.0f} seconds") from exc
    if result.returncode:
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
        reason = next((line for line in lines if line.startswith("Error")), "no message")
        raise SimulationError(f"{name} failed: {reason} See {log}")
    return time.perf_counter() - started


def get_version() -> str:
    from importlib.metadata import version

    return version("eclipse-sumo")
