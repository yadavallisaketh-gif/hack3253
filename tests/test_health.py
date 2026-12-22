"""Tests for the home page and the health check."""

from fastapi.testclient import TestClient

from api.main import MODEL, VERSION, app

client = TestClient(app)


def test_health_returns_status_version_and_model() -> None:
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": VERSION, "model": MODEL}


def test_health_reports_the_agreed_model() -> None:
    assert client.get("/api/health").json()["model"] == "gemma-4-31b-it"


def test_home_page_shows_name_and_tagline() -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "CellProof" in response.text
    assert "No cell, no number." in response.text
