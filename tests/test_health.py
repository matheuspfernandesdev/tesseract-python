"""Smoke tests dos healthchecks e do envelope de erro (RF-02)."""

from __future__ import annotations

from unittest.mock import patch

from app.main import create_app
from fastapi.testclient import TestClient

client = TestClient(create_app())


def test_health_live_returns_ok_without_dependencies() -> None:
    response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_live_echoes_client_request_id() -> None:
    response = client.get("/health/live", headers={"X-Request-ID": "req-123"})
    assert response.headers["X-Request-ID"] == "req-123"


def test_health_live_generates_request_id_when_absent() -> None:
    response = client.get("/health/live")
    assert response.headers.get("X-Request-ID")


def test_health_ready_ok_when_tesseract_available() -> None:
    with patch("app.api.v1.health.pytesseract.get_tesseract_version", return_value="5.3.0"):
        response = client.get("/health/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["tesseract_version"] == "5.3.0"


def test_health_ready_503_when_tesseract_unavailable() -> None:
    with patch(
        "app.api.v1.health.pytesseract.get_tesseract_version",
        side_effect=Exception("not found"),
    ):
        response = client.get("/health/ready")
    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "DEPENDENCY_UNAVAILABLE"
    assert "request_id" in error


def test_unknown_route_404() -> None:
    response = client.get("/does-not-exist")
    assert response.status_code == 404
