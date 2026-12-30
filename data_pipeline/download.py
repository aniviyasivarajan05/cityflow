import hashlib
import logging
import os
import time
from collections.abc import Callable, Iterable
from pathlib import Path

import httpx2

from data_pipeline.dataset import SourceFile
from data_pipeline.errors import PipelineError

logger = logging.getLogger(__name__)

ATTEMPTS = 4
CHUNK_BYTES = 1024 * 1024
TIMEOUT = httpx2.Timeout(30, connect=15)


class RetryableError(Exception):
    pass


def compute_md5(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "md5").hexdigest()


def require_valid(path: Path, file: SourceFile) -> None:
    """Raise unless the file exists and its content matches the published checksum."""
    if not path.is_file():
        raise PipelineError(f"{file.name} is missing. Run the download command first.")
    actual = compute_md5(path)
    if actual != file.md5:
        raise PipelineError(
            f"{file.name} has MD5 {actual}, expected {file.md5}. "
            "Run the download command to replace it."
        )


def fetch(client: httpx2.Client, file: SourceFile, partial: Path) -> None:
    digest = hashlib.md5(usedforsecurity=False)
    try:
        with client.stream("GET", file.url) as response, partial.open("wb") as output:
            if response.status_code == 429 or response.status_code >= 500:
                raise RetryableError(f"HTTP {response.status_code}")
            if response.status_code != 200:
                raise PipelineError(
                    f"{file.name} cannot be downloaded: HTTP {response.status_code}"
                )
            for chunk in response.iter_bytes(CHUNK_BYTES):
                digest.update(chunk)
                output.write(chunk)
    except httpx2.TransportError as exc:
        raise RetryableError(repr(exc)) from exc
    if digest.hexdigest() != file.md5:
        raise RetryableError(f"MD5 {digest.hexdigest()} differs from {file.md5}")


def download_file(
    client: httpx2.Client,
    file: SourceFile,
    folder: Path,
    sleep: Callable[[float], None],
) -> bool:
    """Return False when a valid copy is already present."""
    target = folder / file.name
    if target.is_file() and compute_md5(target) == file.md5:
        logger.info("%s is already valid, skipped", file.name)
        return False

    partial = folder / f"{file.name}.part"
    try:
        for attempt in range(1, ATTEMPTS + 1):
            logger.info("Downloading %s, attempt %d", file.name, attempt)
            try:
                fetch(client, file, partial)
            except RetryableError as exc:
                logger.warning("%s failed: %s", file.name, exc)
                if attempt == ATTEMPTS:
                    raise PipelineError(
                        f"{file.name} failed after {ATTEMPTS} attempts: {exc}"
                    ) from exc
                sleep(2**attempt)
            else:
                # The final name only ever refers to a complete, verified file.
                os.replace(partial, target)
                return True
    finally:
        partial.unlink(missing_ok=True)
    raise AssertionError("unreachable")


def download(
    files: Iterable[SourceFile],
    folder: Path,
    client: httpx2.Client | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Download the files that are missing or invalid and return how many there were."""
    folder.mkdir(parents=True, exist_ok=True)
    with client or httpx2.Client(timeout=TIMEOUT, follow_redirects=True) as session:
        return sum(download_file(session, file, folder, sleep) for file in files)
