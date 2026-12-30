from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def test_unknown_route_returns_json_error(client: TestClient) -> None:
    response = client.get("/missing")

    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "not_found", "message": "Not Found", "details": None}
    }


def test_validation_and_unexpected_errors_share_one_format(settings: Settings) -> None:
    app: FastAPI = create_app(settings)

    @app.get("/double/{number}")
    async def double(number: int) -> int:
        return number * 2

    @app.get("/broken")
    async def broken() -> None:
        raise RuntimeError("internal detail")

    client = TestClient(app, raise_server_exceptions=False)
    invalid = client.get("/double/abc")
    broken_response = client.get("/broken")

    assert invalid.status_code == 422
    assert invalid.json()["error"]["details"][0]["location"] == ["path", "number"]
    assert broken_response.status_code == 500
    assert broken_response.json()["error"]["code"] == "internal_server_error"
    assert "internal detail" not in broken_response.text


def test_cors_allows_only_configured_origins(client: TestClient) -> None:
    allowed = client.get("/", headers={"Origin": "http://frontend.test"})
    blocked = client.get("/", headers={"Origin": "http://other.test"})

    assert allowed.headers["access-control-allow-origin"] == "http://frontend.test"
    assert "access-control-allow-origin" not in blocked.headers


def test_cors_origins_accept_a_comma_separated_list() -> None:
    settings = Settings(_env_file=None, cors_origins="http://a.test, http://b.test")

    assert settings.cors_origins == ["http://a.test", "http://b.test"]
