from collections.abc import Callable

from fastapi.testclient import TestClient


def test_health_returns_ok(client: TestClient) -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "dev"}


def test_health_reports_the_version_the_deploy_set(browser: Callable[..., TestClient]) -> None:
    response = browser(app_version="0123abc").get("/health")

    assert response.json() == {"status": "ok", "version": "0123abc"}


def test_unknown_path_returns_404(client: TestClient) -> None:
    response = client.get("/api/v1/does-not-exist")

    assert response.status_code == 404
