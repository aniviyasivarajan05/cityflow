from fastapi.testclient import TestClient


def test_city_returns_configured_values(client: TestClient) -> None:
    response = client.get("/api/v1/city")

    assert response.status_code == 200
    assert response.json() == {
        "name": "Kochi",
        "state": "Kerala",
        "country": "India",
        "latitude": 9.9312,
        "longitude": 76.2673,
    }
