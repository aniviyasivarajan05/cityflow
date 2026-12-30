import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import Settings


def test_city_returns_configured_values(client: TestClient) -> None:
    response = client.get("/api/v1/city")

    assert response.status_code == 200
    assert response.json() == {
        "name": "Kochi",
        "state": "Kerala",
        "country": "India",
        "latitude": 9.9312,
        "longitude": 76.2673,
        "timezone": "Asia/Kolkata",
    }


@pytest.mark.parametrize("timezone", ["Nowhere/City", "", "../etc"])
def test_unknown_time_zone_is_rejected(timezone: str) -> None:
    with pytest.raises(ValidationError, match="Unknown IANA time zone"):
        Settings(_env_file=None, city_timezone=timezone)
