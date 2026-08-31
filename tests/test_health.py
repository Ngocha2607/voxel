from fastapi.testclient import TestClient


def test_health_returns_200(client: TestClient, health_url: str) -> None:
    response = client.get(health_url)
    assert response.status_code == 200
    assert response.json()["status"] == "ok"