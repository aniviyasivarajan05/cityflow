"""Starts the SUMO programs of the installed Python package."""

import logging
import os
import subprocess
import threading
import time
from collections.abc import Sequence
from pathlib import Path

import sumo

from simulation.errors import RunCancelledError, SimulationError
from simulation.processes import bind_to_this_process

logger = logging.getLogger(__name__)

POLL_SECONDS = 0.5


def run_program(
    name: str,
    arguments: Sequence[str | Path],
    log: Path,
    timeout: float | None = None,
    stop: threading.Event | None = None,
) -> float:
    """Run a program, keep its messages in `log` and return the seconds it took.

    The program is ended if `stop` is set, if it takes too long or if this process ends.
    """
    program = Path(sumo.SUMO_HOME) / "bin" / name
    return run_command(name, [program, *arguments], log, timeout, stop)


def run_command(
    name: str,
    command: Sequence[str | Path],
    log: Path,
    timeout: float | None = None,
    stop: threading.Event | None = None,
    folder: Path | None = None,
) -> float:
    """Run any program in the same way as `run_program`, from `folder` if one is given."""
    log.parent.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    # The variable applies to this process only. System settings stay as they are.
    environment = os.environ | {"SUMO_HOME": str(sumo.SUMO_HOME)}
    with log.open("w", encoding="utf-8") as output:
        process = subprocess.Popen(
            [*map(str, command)],
            cwd=folder,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            env=environment,
            # Ctrl+C is meant for this process, which then ends the program itself.
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
        try:
            bind_to_this_process(process)
            while True:
                try:
                    code = process.wait(POLL_SECONDS)
                    break
                except subprocess.TimeoutExpired:
                    if stop is not None and stop.is_set():
                        raise RunCancelledError(f"{name} was cancelled") from None
                    if timeout is not None and time.perf_counter() - started > timeout:
                        raise SimulationError(
                            f"{name} took longer than {timeout:.0f} seconds"
                        ) from None
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
    if code:
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
        reason = next((line for line in lines if line.startswith("Error")), "no message")
        raise SimulationError(f"{name} failed: {reason} See {log}")
    return time.perf_counter() - started


def get_version() -> str:
    from importlib.metadata import version

    return version("eclipse-sumo")
