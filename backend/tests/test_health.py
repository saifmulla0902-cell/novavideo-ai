from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import create_app


def test_health_endpoint() -> None:
    app = create_app()
    client = TestClient(app)

    response = client.get("/api/v1/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["service"] == "NovaVideo AI API"


def test_readiness_unconfigured_message() -> None:
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None)
    client = TestClient(app)

    response = client.get("/api/v1/system/readiness")
    assert response.status_code == 200
    payload = response.json()
    assert payload["image_provider_configured"] is False
    assert payload["video_provider_configured"] is False
    assert payload["provider_message"] == "AI generation provider is not configured yet."


def test_readiness_with_image_provider() -> None:
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None,
        CLOUDFLARE_ACCOUNT_ID="acct-test",
        CLOUDFLARE_API_TOKEN="tok-test",
    )
    client = TestClient(app)

    response = client.get("/api/v1/system/readiness")
    assert response.status_code == 200
    payload = response.json()
    assert payload["image_provider_configured"] is True
    assert payload["video_provider_configured"] is False
