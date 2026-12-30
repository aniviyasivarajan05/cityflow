from fastapi.testclient import TestClient

from app import __version__


def test_root_returns_app_info(client: TestClient) -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert response.json() == {
        "name": "CityFlow Test",
        "version": __version__,
        "environment": "staging",
    }
