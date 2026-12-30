import hashlib
from collections.abc import Callable
from pathlib import Path

import httpx2
import pytest

from data_pipeline.dataset import SourceFile
from data_pipeline.download import ATTEMPTS, download, require_valid
from data_pipeline.errors import PipelineError

CONTENT = b"time,1001\n" * 1000
FILE = SourceFile("speeds.csv", hashlib.md5(CONTENT).hexdigest())


class Server:
    """Answers with the given responses in turn, repeating the last one."""

    def __init__(self, *responses: httpx2.Response | Exception) -> None:
        self.responses = list(responses)
        self.requests = 0

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests += 1
        remaining = len(self.responses) > 1
        response = self.responses.pop(0) if remaining else self.responses[0]
        if isinstance(response, Exception):
            raise response
        return response


@pytest.fixture
def fetch(tmp_path: Path) -> Callable[[Server], int]:
    def run(server: Server) -> int:
        client = httpx2.Client(transport=httpx2.MockTransport(server))
        return download([FILE], tmp_path, client, sleep=lambda _: None)

    return run


def ok(content: bytes = CONTENT) -> httpx2.Response:
    return httpx2.Response(200, content=content)


def test_file_is_saved_and_then_skipped(
    tmp_path: Path, fetch: Callable[[Server], int]
) -> None:
    server = Server(ok())

    assert fetch(server) == 1
    assert (tmp_path / FILE.name).read_bytes() == CONTENT
    assert fetch(server) == 0
    assert server.requests == 1


def test_invalid_file_is_replaced(
    tmp_path: Path, fetch: Callable[[Server], int]
) -> None:
    (tmp_path / FILE.name).write_bytes(b"incomplete")

    assert fetch(Server(ok())) == 1
    require_valid(tmp_path / FILE.name, FILE)


@pytest.mark.parametrize(
    "failure", [httpx2.Response(503), httpx2.ReadTimeout("slow"), ok(b"changed")]
)
def test_temporary_failure_is_retried(
    fetch: Callable[[Server], int], failure: httpx2.Response | Exception
) -> None:
    server = Server(failure, ok())

    assert fetch(server) == 1
    assert server.requests == 2


def test_wrong_checksum_leaves_nothing_behind(
    tmp_path: Path, fetch: Callable[[Server], int]
) -> None:
    server = Server(*(ok(b"changed") for _ in range(ATTEMPTS)))

    with pytest.raises(PipelineError, match="MD5"):
        fetch(server)
    assert server.requests == ATTEMPTS
    assert list(tmp_path.iterdir()) == []


def test_missing_file_is_not_retried(fetch: Callable[[Server], int]) -> None:
    server = Server(httpx2.Response(404))

    with pytest.raises(PipelineError, match="HTTP 404"):
        fetch(server)
    assert server.requests == 1


def test_checksum_is_required_before_use(tmp_path: Path) -> None:
    path = tmp_path / FILE.name
    with pytest.raises(PipelineError, match="missing"):
        require_valid(path, FILE)
    path.write_bytes(b"changed")
    with pytest.raises(PipelineError, match="expected"):
        require_valid(path, FILE)
