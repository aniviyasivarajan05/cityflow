"""Ends started programs together with this process and keeps the computer awake meanwhile."""

import ctypes
import logging
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

logger = logging.getLogger(__name__)

EXTENDED_LIMITS = 9  # JobObjectExtendedLimitInformation
KILL_ON_CLOSE = 0x2000
CONTINUOUS, SYSTEM_REQUIRED = 0x80000000, 0x1


class BasicLimits(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", ctypes.c_uint32),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", ctypes.c_uint32),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", ctypes.c_uint32),
        ("SchedulingClass", ctypes.c_uint32),
    ]


class ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", BasicLimits),
        ("IoInfo", ctypes.c_uint64 * 6),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


@lru_cache
def create_job() -> int | None:
    """A job object of Windows. It ends its programs when the last handle is closed.

    The handle stays open as long as this process runs, however that ends.
    """
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = ctypes.c_void_p
    job = kernel.CreateJobObjectW(None, None)
    limits = ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = KILL_ON_CLOSE
    if not job or not kernel.SetInformationJobObject(
        ctypes.c_void_p(job), EXTENDED_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits)
    ):
        logger.warning("Programs may outlive this process: %s", ctypes.get_last_error())
        return None
    return job


def bind_to_this_process(process: subprocess.Popen) -> None:
    """Windows keeps started programs running after their parent was ended."""
    if sys.platform != "win32" or (job := create_job()) is None:
        return
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = ctypes.c_void_p(int(process._handle))
    if not kernel.AssignProcessToJobObject(ctypes.c_void_p(job), handle):
        logger.debug("A program could not be bound: %s", ctypes.get_last_error())


@contextmanager
def stay_awake() -> Iterator[None]:
    """Ask Windows not to go into standby because nobody uses the computer.

    The request ends with the block or the process and changes no setting. The screen may
    still turn off, and Windows may ignore the request on battery.
    """
    if sys.platform != "win32":
        yield
        return
    kernel = ctypes.WinDLL("kernel32")
    kernel.SetThreadExecutionState.argtypes = [ctypes.c_uint32]
    kernel.SetThreadExecutionState(CONTINUOUS | SYSTEM_REQUIRED)
    try:
        yield
    finally:
        kernel.SetThreadExecutionState(CONTINUOUS)
