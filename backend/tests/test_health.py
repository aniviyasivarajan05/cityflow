import asyncio
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

READY_URL = "/api/v1/health/ready"


@pytest.fixture
def postgres(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    ping = AsyncMock(return_value=None)
    monkeypatch.setattr("app.database.readiness.ping_postgres", ping)
    return ping


@pytest.fixture
def redis(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    ping = AsyncMock(return_value=None)
    monkeypatch.setattr("app.database.readiness.ping_redis", ping)
    return ping


def test_health_does_not_contact_services(
    client: TestClient, postgres: AsyncMock, redis: AsyncMock
) -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    postgres.assert_not_called()
    redis.assert_not_called()


def test_ready_when_all_services_are_up(
    client: TestClient, postgres: AsyncMock, redis: AsyncMock
) -> None:
    response = client.get(READY_URL)

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "services": {
            "postgres": {"status": "up", "detail": None},
            "redis": {"status": "up", "detail": None},
        },
    }


@pytest.mark.parametrize("down", [{"postgres"}, {"redis"}, {"postgres", "redis"}])
def test_not_ready_when_a_service_is_down(
    client: TestClient, postgres: AsyncMock, redis: AsyncMock, down: set[str]
) -> None:
    pings = {"postgres": postgres, "redis": redis}
    for name in down:
        pings[name].side_effect = ConnectionRefusedError("secret-host refused")

    response = client.get(READY_URL)

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_ready"
    for name in pings:
        expected = "down" if name in down else "up"
        assert body["services"][name]["status"] == expected
    assert "secret-host" not in response.text


def test_not_ready_when_a_service_hangs(
    client: TestClient, postgres: AsyncMock, redis: AsyncMock
) -> None:
    async def hang(_: object) -> None:
        await asyncio.sleep(30)

    postgres.side_effect = hang

    response = client.get(READY_URL)

    assert response.status_code == 503
    assert response.json()["services"]["postgres"] == {
        "status": "down",
        "detail": "Connection timed out",
    }
